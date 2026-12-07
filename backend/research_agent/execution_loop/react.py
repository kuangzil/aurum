from backend.llm import StructuredLLM
from backend.research_agent.execution_loop.actions import execute_experiment
from backend.research_agent.schemas import DIAGNOSTICS, DiagnosticDecision, HypothesisSpec
from backend.research_agent.storage.research import ResearchRepository
from backend.research_agent.skill_engine.engine import selected_skill
from backend.research_agent.tools import QuantEngine
from backend.trace import Reporter


async def run_react_loop(state, *, llm: StructuredLLM, engine: QuantEngine,
                         repository: ResearchRepository, report: Reporter):
    run = repository.run(state['round_id'])
    hid = run['current_hypothesis_id']
    spec = HypothesisSpec.model_validate_json(repository.hypothesis(hid)['factor_spec_json'])
    actions = {key: schema.model_json_schema() for key, schema in engine.actions.items() if key in DIAGNOSTICS}
    used = len({e['run_key'] for e in repository.experiments(hid) if e['phase'] == 'diagnostic'})
    for _ in range(used, run['diagnostic_budget']):
        if not actions:
            break
        decision = await llm.generate(DiagnosticDecision,
            'Choose one registered diagnostic action or stop. Inherit the frozen specification; never redefine '
            'primary settings. Arguments must match the supplied action schema. Every new diagnostic is exploratory. '
            'Use observed tool results to decide whether another diagnostic can address an unresolved limitation. '
            'The selected skill is optional procedural guidance; it cannot override frozen settings or budgets.',
            {'spec': spec.model_dump(mode='json'), 'actions': actions, 'selected_skill': selected_skill(run),
             'observations': repository.experiments(hid), 'remaining_calls': run['diagnostic_budget'] - used})
        if decision.action == 'stop':
            break
        await execute_experiment(run['round_id'], hid, decision.action, decision.parameters,
                                 'diagnostic', decision.reason, repository=repository, engine=engine, report=report)
        used += 1
    with repository.step(run['round_id'], 'submit_result'):
        pass
    return state
