import asyncio
import json

from backend.llm import StructuredLLM
from backend.research_agent.skill_engine.evolution.generator import generate
from backend.research_agent.skill_engine.retrieval.pipeline import Pipeline
from backend.research_agent.skill_engine.schema import EvolutionOutcome, Selection
from backend.research_agent.storage.research import ResearchRepository
from backend.research_agent.tools import QuantEngine
from backend.trace import logger


def facts_for_run(run: dict, engine: QuantEngine) -> dict[str, str | bool]:
    manifest = json.loads(run['manifest_json'])
    return {'dataset_id': manifest['dataset_id'], 'dataset_version': manifest['dataset_version'],
            'evidence_kind': manifest['evidence_kind'], 'engine_version': engine.engine_version,
            **{f'field:{name}': True for name in manifest['field_units']}}


def selected_skill(run: dict) -> dict | None:
    selection = json.loads(run['context_json']).get('skill_engine')
    return selection['selected'] if selection is not None else None


class SkillEngine:
    def __init__(self, pipeline: Pipeline):
        self.pipeline = pipeline

    async def select(self, query: str, llm: StructuredLLM, tools: set[str], facts: dict[str, str | bool]) -> dict:
        candidates = await asyncio.to_thread(self.pipeline.retrieve, query, tools, facts)
        selected = None
        reason = 'No relevant eligible active skill'
        if candidates:
            choice = await llm.generate(Selection,
                'Select at most one reusable research procedure appropriate for the current task. '
                'Only candidate metadata is shown. Return skill_id=null when none is suitable. '
                'Use only supplied skill IDs. A skill guides existing tools; it cannot grant new capabilities '
                'or override research methodology, preregistration, budgets or evidence requirements.',
                {'query': query, 'candidates': candidates, 'authorized_tools': sorted(tools), 'facts': facts})
            reason = choice.reason
            if choice.skill_id is not None:
                if choice.skill_id not in {item['skill_id'] for item in candidates}:
                    raise ValueError('Selected skill was not among retrieved candidates')
                document = await asyncio.to_thread(self.pipeline.registry.load, choice.skill_id, tools, facts)
                selected = {'skill_id': choice.skill_id, 'content': document}
        return {'candidates': candidates, 'selected': selected, 'reason': reason}

    async def evolve(self, repository: ResearchRepository, round_id: str, llm: StructuredLLM,
                     engine: QuantEngine) -> EvolutionOutcome:
        # Evolution is optional after success; its failures must not change the research result.
        try:
            async with asyncio.timeout(self.pipeline.config.generation_timeout_seconds):
                run = repository.run(round_id)
                return await generate(repository, round_id, llm, self.pipeline, set(engine.actions),
                                      facts_for_run(run, engine))
        except Exception as exc:
            logger.exception('Skill generation failed for completed research round %s', round_id)
            return EvolutionOutcome(status='failed', detail=f'{type(exc).__name__}: {exc}')
