import asyncio

from backend.research_agent.schemas import CorrectionMetrics, DIAGNOSTICS, ExperimentOutput, HypothesisSpec
from backend.research_agent.storage.research import ResearchRepository
from backend.research_agent.tools import QuantEngine
from backend.trace import Reporter, TraceEvent


async def execute_experiment(round_id, hypothesis_id, action, parameters, phase, reason,
                             *, repository: ResearchRepository, engine: QuantEngine, report: Reporter):
    if phase in ('diagnostic', 'supplementary'):
        if action not in DIAGNOSTICS:
            raise ValueError('Only registered diagnostic actions are allowed')
        if set(parameters) & (set(HypothesisSpec.model_fields) | {'spec', 'dataset_version', 'spec_version'}):
            raise ValueError('Diagnostics cannot redefine a frozen specification')
    parameters = engine.actions[action].model_validate(parameters).model_dump(mode='json')
    experiment, should_run = repository.register_experiment(
        round_id, hypothesis_id, action, parameters, phase, engine.engine_version, reason)
    if not should_run:
        return experiment
    await report(TraceEvent(agent='research', stage=action,
                            detail=f"Executing registered experiment {experiment['experiment_id']}"))
    try:
        spec = HypothesisSpec.model_validate_json(repository.hypothesis(hypothesis_id)['factor_spec_json'])
        original = spec.model_dump_json()
        output = await asyncio.to_thread(engine.run_experiment, action, spec,
                                         experiment['dataset_version'], parameters)
        output = ExperimentOutput.model_validate(output)
        if spec.model_dump_json() != original:
            raise ValueError('Quantitative tool mutated its frozen specification')
        if (output.dataset_version != experiment['dataset_version'] or
                output.engine_version != engine.engine_version or output.spec_version != experiment['spec_version']):
            raise ValueError('Quantitative output version mismatch')
        if action == 'multiple_testing':
            corrected = CorrectionMetrics.model_validate(output.metrics)
            expected = {member['hypothesis_id'] for member in parameters['members']}
            if set(corrected.hypothesis_ids) != expected:
                raise ValueError('Correction must retain the complete primary family')
        repository.finish_experiment(round_id, experiment['experiment_id'], output)
    except BaseException as exc:
        repository.finish_experiment(round_id, experiment['experiment_id'], None, f'{type(exc).__name__}: {exc}')
        raise
    return repository.experiment(experiment['experiment_id'])
