import asyncio
import json

from backend.llm import StructuredLLM
from backend.research_agent.skill_engine.retrieval.pipeline import Pipeline
from backend.research_agent.skill_engine.schema import EvolutionOutcome, Proposal, Selection, Skill
from backend.research_agent.storage.research import ResearchRepository


def successful_trajectory(repository: ResearchRepository, round_id: str) -> list[dict]:
    run = repository.run(round_id)
    if run['state'] != 'completed':
        return []
    context = json.loads(run['context_json'])
    selection = context.get('skill_engine')
    if selection is None or selection['selected'] is not None:
        return []
    hypotheses = repository.hypotheses(round_id)
    if not hypotheses or any(h['status'] not in ('validated', 'rejected') for h in hypotheses):
        return []
    trajectory = []
    for hypothesis in hypotheses:
        summary = json.loads(hypothesis['evidence_summary'])
        review = repository.review(summary['result_id'])
        if summary['provenance_errors'] or review.provenance_check != 'passed':
            return []
        experiments = repository.experiments(hypothesis['hypothesis_id'])
        if not experiments or any(e['execution_status'] != 'success' for e in experiments):
            return []
        for experiment in experiments:
            result = json.loads(experiment['result_json'])
            if result['evidence_kind'] != 'empirical':
                return []
            trajectory.append({
                'experiment_id': experiment['experiment_id'], 'run_at': experiment['run_at'],
                'action': experiment['action'], 'phase': experiment['phase'],
                'parameters': json.loads(experiment['params_json']), 'reason': experiment['reason'],
                'specification': json.loads(hypothesis['factor_spec_json']), 'result': result,
                'review_outcome': review.suggested_verdict,
            })
    return sorted(trajectory, key=lambda item: (item['run_at'], item['experiment_id']))


async def generate(repository: ResearchRepository, round_id: str, llm: StructuredLLM,
                   pipeline: Pipeline, tools: set[str], facts: dict[str, str | bool]) -> EvolutionOutcome:
    trajectory = successful_trajectory(repository, round_id)
    if not trajectory:
        return EvolutionOutcome(status='skipped', detail='No eligible successful trajectory without an existing skill')
    registry = pipeline.registry
    if not registry.claim_evolution(round_id):
        return EvolutionOutcome(status='skipped', detail='Skill generation was already attempted for this round')
    run = repository.run(round_id)
    used_tools = {step['action'] for step in trajectory} & tools
    proposal = await llm.generate(Proposal,
        'Decide whether this successfully completed, independently reviewed research procedure is reusable. '
        'Return skill=null for one-off work or insufficient procedural evidence. If reusable, describe a concise '
        'procedure using only the supplied successful authorized tools. Instructions must be plain procedural '
        'Markdown, never executable code, shell commands, new tools, source edits, or weight updates. '
        'Preserve preregistration, frozen specifications, diagnostic budgets and independent review. '
        'A rejected hypothesis can teach a reusable procedure, but never promise positive results. '
        'Use only supplied fact keys and exact values for preconditions. Include conditions needed for safe reuse; '
        'do not copy secrets, user messages, run identifiers, or empirical numbers into the skill.',
        {'query': run['question'], 'trajectory': trajectory, 'authorized_tools': sorted(used_tools), 'facts': facts})
    if proposal.skill is None:
        outcome = EvolutionOutcome(status='skipped', detail=proposal.reason)
    else:
        skill = Skill(**proposal.skill.model_dump(), source_round_id=round_id)
        if not skill.eligible(used_tools, facts) or '```' in skill.instructions:
            raise ValueError('Generated skill must use observed authorized tools and satisfied preconditions without code blocks')
        similar = await asyncio.to_thread(pipeline.retrieve, skill.searchable_text(), tools, facts, include_candidates=True)
        duplicate = None
        if similar:
            choice = await llm.generate(Selection,
                'Compare the proposed reusable procedure with these existing skill metadata records. '
                'Return an existing skill_id only if it covers the same procedure and scope, otherwise null. '
                'Candidates count as existing skills too; never select an ID outside the supplied list.',
                {'proposed': skill.model_dump(mode='json'), 'existing': similar})
            if choice.skill_id is not None and choice.skill_id not in {item['skill_id'] for item in similar}:
                raise ValueError('Duplicate decision referenced an unknown skill')
            duplicate = choice.skill_id
        if duplicate is not None:
            outcome = EvolutionOutcome(status='skipped', detail='Equivalent skill already exists', skill_id=duplicate)
        else:
            await asyncio.to_thread(registry.save, skill)
            outcome = EvolutionOutcome(status='candidate', detail=proposal.reason, skill_id=skill.skill_id)
    registry.finish_evolution(round_id, outcome.model_dump_json())
    return outcome
