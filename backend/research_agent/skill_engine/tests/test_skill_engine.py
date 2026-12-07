import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from pydantic import BaseModel, ConfigDict

from backend.config import ResearchSettings, Settings
from backend.research_agent.graph import build_research_graph
from backend.research_agent.service import ChatRequest, run_research
from backend.research_agent.schemas import DatasetManifest, DiagnosticDecision, Hypotheses, ResearchPlan
from backend.research_agent.skill_engine.config import SkillSettings
from backend.research_agent.skill_engine.engine import SkillEngine
from backend.research_agent.skill_engine.retrieval.pipeline import Pipeline
from backend.research_agent.skill_engine.schema import Proposal, Selection, Skill, SkillDraft
from backend.research_agent.skill_engine.storage.registry import Registry, parse, render
from backend.research_agent.storage.research import ResearchRepository
from backend.research_agent.storage.sqlite import Database, MessageRepository

TOOLS = {'evaluate_factor', 'walk_forward', 'multiple_testing'}
FACTS = {'evidence_kind': 'empirical', 'field:close': True}


class Embeddings:
    model_id = 'test-bi-encoder'

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.append(list(texts))
        return [[1.0, 0.0] if any(word in text.lower() for word in ('gold', 'momentum', 'trend', 'bullion'))
                else [0.0, 1.0] for text in texts]


class Reranker:
    def __init__(self):
        self.calls = []

    def rank(self, query, records, limit, minimum):
        self.calls.append([row['skill_id'] for row in records])
        return [dict(row, cross_score=1.0) for row in records if 1.0 >= minimum][:limit]


class Model:
    def __init__(self, proposal=None, select=True):
        self.proposal, self.select = proposal, select
        self.calls = []

    async def generate(self, schema, instructions, payload):
        self.calls.append((schema, payload))
        if schema is Proposal:
            return Proposal(skill=self.proposal, reason='Reusable observed research procedure')
        if schema is Selection:
            candidates = payload['existing'] if 'existing' in payload else payload['candidates']
            return Selection(skill_id=candidates[0]['skill_id'] if self.select else None, reason='Procedural match')
        raise AssertionError(schema)


def draft(**changes):
    data = dict(name='Gold momentum evaluation', description='Evaluate gold momentum using frozen specifications.',
                category='quantitative research', tags=['gold', 'momentum'], preconditions=FACTS,
                required_tools=['evaluate_factor', 'walk_forward'],
                instructions='1. Freeze the gold momentum specification.\n2. Use evaluate_factor then walk_forward.')
    return SkillDraft(**(data | changes))


def successful_repository(round_id='ROUND-test', **run_changes):
    run = {'round_id': round_id, 'state': 'completed', 'question': 'Evaluate gold momentum',
           'context_json': json.dumps({'skill_engine': {'selected': None}}),
           'manifest_json': json.dumps({'dataset_id': 'gold', 'dataset_version': 'v1',
                                        'evidence_kind': 'empirical', 'field_units': {'close': 'USD'}})} | run_changes
    hypothesis = {'hypothesis_id': 'H1', 'status': 'validated', 'factor_spec_json': '{"factor":"momentum"}',
                  'evidence_summary': '{"result_id":"RESULT-test","provenance_errors":[]}'}
    experiments = [{'experiment_id': f'EXP-{action}', 'run_at': f'2026-01-01T00:00:0{index}+00:00',
                    'action': action, 'phase': 'primary', 'params_json': '{}', 'reason': 'Registered experiment',
                    'execution_status': 'success',
                    'result_json': '{"execution_status":"success","evidence_kind":"empirical","metrics":{"score":0.5}}'}
                   for index, action in enumerate(['evaluate_factor', 'walk_forward'])]
    return SimpleNamespace(run=lambda _: run, hypotheses=lambda _: [hypothesis], experiments=lambda _: experiments,
                           review=lambda _: SimpleNamespace(provenance_check='passed', suggested_verdict='accept'))


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.db = Database(self.root / 'research.sqlite3')
        self.embeddings, self.reranker = Embeddings(), Reranker()
        self.config = SkillSettings(_env_file=None, directory=self.root / 'skills')
        self.registry = Registry(self.db, self.config.directory, self.embeddings)
        self.pipeline = Pipeline(self.registry, self.reranker, self.config)
        self.skills = SkillEngine(self.pipeline)
        self.quant = SimpleNamespace(actions={name: None for name in TOOLS}, engine_version='test-1')

    def add(self, status='active', **changes):
        skill = Skill(**draft(**changes).model_dump(), status=status)
        self.registry.save(skill)
        return skill

    def test_markdown_round_trip_and_persistent_embedding_cache(self):
        skill = self.add(status='candidate', name='黄金动量', description='Description:\n---\nMore detail')
        self.assertEqual(parse(render(skill)), skill)
        self.assertEqual(len(self.embeddings.calls), 1)
        self.registry.sync()
        active_path = self.registry.activate(skill.skill_id)
        self.assertEqual(len(self.embeddings.calls), 1)
        self.assertFalse(self.registry.path(skill).exists())
        self.assertEqual(parse(active_path.read_text()).status, 'active')
        reopened = Registry(self.db, self.config.directory, self.embeddings)
        reopened.sync()
        self.assertEqual(len(self.embeddings.calls), 1)
        updated = reopened.get(skill.skill_id).model_copy(update={'instructions': 'Use evaluate_factor for gold momentum.'})
        active_path.write_text(render(updated))
        reopened.sync()
        self.assertEqual(len(self.embeddings.calls), 2)
        self.assertEqual(reopened.get(skill.skill_id).instructions, updated.instructions)
        active_path.unlink()
        reopened.sync()
        self.assertEqual(reopened.records(), [])
        with self.db.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM skill_fts').fetchone()[0], 0)

    def test_model_change_rebuilds_vectors(self):
        self.add()
        self.embeddings.model_id = 'test-bi-encoder-v2'
        self.registry.sync()
        self.assertEqual(len(self.embeddings.calls), 2)
        self.assertEqual(self.registry.records()[0]['model_id'], 'test-bi-encoder-v2')

    def test_dense_fallback_filters_status_tools_and_preconditions(self):
        skill = self.add()
        self.add(status='candidate')
        self.add(required_tools=['unauthorized_tool'])
        self.add(preconditions={'dataset_id': 'unavailable'})
        self.add(preconditions={'evidence_kind': 'synthetic'})
        result = self.pipeline.retrieve('bullion trend', TOOLS, FACTS)
        self.assertEqual([row['skill_id'] for row in result], [skill.skill_id])
        self.assertNotIn('instructions', result[0])
        self.assertEqual(self.pipeline.retrieve('weather forecast', TOOLS, FACTS), [])
        self.assertEqual(self.pipeline.retrieve('', TOOLS, FACTS), [])
        self.config.min_cross_score = 2.0
        self.assertEqual(self.pipeline.retrieve('gold momentum', TOOLS, FACTS), [])

    def test_configured_funnel_and_unsuitable_lexical_fallback(self):
        for index in range(12):
            self.add(name=f'Gold momentum {index}')
        result = self.pipeline.retrieve('gold momentum', TOOLS, FACTS)
        self.assertEqual(len(self.reranker.calls[-1]), 10)
        self.assertEqual(len(result), 3)
        self.config.bm25_top_k, self.config.bi_encoder_top_k, self.config.cross_encoder_top_k = 4, 2, 1
        result = self.pipeline.retrieve('gold momentum', TOOLS, FACTS)
        self.assertEqual(len(self.reranker.calls[-1]), 2)
        self.assertEqual(len(result), 1)

    def test_fallback_when_lexical_candidates_fail_semantic_threshold(self):
        self.config.bi_encoder_top_k, self.config.cross_encoder_top_k = 1, 1
        irrelevant = self.add(name='Weather lexicalmatch', description='Weather', tags=[], instructions='Weather only.')
        relevant = self.add(name='Bullion trend', description='Bullion trend', tags=[], instructions='Follow the trend.')
        # Only the irrelevant skill matches the lexical token; the query embedding points to the relevant one.
        with patch.object(self.embeddings, 'embed', return_value=[[1.0, 0.0]]):
            result = self.pipeline.retrieve('lexicalmatch', TOOLS, FACTS)
        self.assertEqual([row['skill_id'] for row in result], [relevant.skill_id])
        self.assertNotEqual(result[0]['skill_id'], irrelevant.skill_id)

    async def test_selection_exposes_only_metadata_then_loads_one_file(self):
        self.add()
        self.add(name='Gold trend research')
        model = Model()
        selection = await self.skills.select('gold momentum', model, TOOLS, FACTS)
        payload = model.calls[0][1]
        self.assertEqual(len(payload['candidates']), 2)
        self.assertTrue(all('instructions' not in row and 'content' not in row for row in payload['candidates']))
        chosen = selection['selected']
        self.assertEqual(parse(chosen['content']).skill_id, chosen['skill_id'])
        declined = await self.skills.select('gold momentum', Model(select=False), TOOLS, FACTS)
        self.assertIsNone(declined['selected'])
        unknown = SimpleNamespace(generate=AsyncMock(return_value=Selection(skill_id='unknown', reason='invalid')))
        with self.assertRaisesRegex(ValueError, 'retrieved candidates'):
            await self.skills.select('gold momentum', unknown, TOOLS, FACTS)

    async def test_creation_approval_retrieval_and_reuse_end_to_end(self):
        model = Model(proposal=draft())
        first = await self.skills.evolve(successful_repository(), 'ROUND-test', model, self.quant)
        self.assertEqual(first.status, 'candidate')
        skill = self.registry.get(first.skill_id)
        self.assertEqual(skill.source_round_id, 'ROUND-test')
        self.assertEqual(skill.status, 'candidate')
        self.assertEqual(self.pipeline.retrieve('gold momentum', TOOLS, FACTS), [])
        duplicate = await self.skills.evolve(successful_repository('ROUND-next'), 'ROUND-next', model, self.quant)
        self.assertEqual(duplicate.status, 'skipped')
        self.assertEqual(duplicate.skill_id, first.skill_id)
        self.assertEqual(len(self.registry.records()), 1)
        self.registry.activate(first.skill_id)
        selection = await self.skills.select('gold momentum', model, TOOLS, FACTS)
        self.assertEqual(selection['selected']['skill_id'], first.skill_id)
        reused = successful_repository('ROUND-reuse', context_json=json.dumps({'skill_engine': selection}))
        outcome = await self.skills.evolve(reused, 'ROUND-reuse', model, self.quant)
        self.assertEqual(outcome.status, 'skipped')
        repeated = await self.skills.evolve(successful_repository(), 'ROUND-test', model, self.quant)
        self.assertIn('already attempted', repeated.detail)

    async def test_generation_requires_success_not_only_retrieval_miss(self):
        model = Model(proposal=draft())
        blocked = successful_repository(state='blocked')
        outcome = await self.skills.evolve(blocked, 'ROUND-test', model, self.quant)
        self.assertEqual(outcome.status, 'skipped')
        insufficient = successful_repository()
        insufficient.experiments('H1')[0]['execution_status'] = 'insufficient_sample'
        outcome = await self.skills.evolve(insufficient, 'ROUND-test', model, self.quant)
        self.assertEqual(outcome.status, 'skipped')
        bad_review = successful_repository()
        bad_review.review = lambda _: SimpleNamespace(provenance_check='failed')
        outcome = await self.skills.evolve(bad_review, 'ROUND-test', model, self.quant)
        self.assertEqual(outcome.status, 'skipped')
        self.assertEqual(model.calls, [])
        self.assertEqual(self.registry.records(), [])

    async def test_generation_errors_and_timeout_preserve_completed_result(self):
        repository = successful_repository()
        failing = SimpleNamespace(generate=AsyncMock(side_effect=RuntimeError('Provider unavailable')))
        with self.assertLogs('aurum.trace', level='ERROR'):
            outcome = await self.skills.evolve(repository, 'ROUND-test', failing, self.quant)
        self.assertEqual(outcome.status, 'failed')
        self.assertEqual(repository.run('ROUND-test')['state'], 'completed')
        self.assertEqual(self.registry.records(), [])

        async def slow(*args):
            await asyncio.sleep(1)

        self.config.generation_timeout_seconds = 0.01
        with self.assertLogs('aurum.trace', level='ERROR'):
            outcome = await self.skills.evolve(successful_repository('ROUND-slow'), 'ROUND-slow',
                                               SimpleNamespace(generate=slow), self.quant)
        self.assertEqual(outcome.status, 'failed')
        self.assertIn('TimeoutError', outcome.detail)

    async def test_generation_rejects_unobserved_tools_and_can_decline(self):
        with self.assertLogs('aurum.trace', level='ERROR'):
            outcome = await self.skills.evolve(successful_repository(), 'ROUND-test',
                Model(proposal=draft(required_tools=['arbitrary_shell'])), self.quant)
        self.assertEqual(outcome.status, 'failed')
        outcome = await self.skills.evolve(successful_repository('ROUND-decline'), 'ROUND-decline', Model(), self.quant)
        self.assertEqual(outcome.status, 'skipped')
        self.assertEqual(self.registry.records(), [])

    async def test_service_returns_successful_response_when_generation_fails(self):
        repository = ResearchRepository(self.db)
        memory = SimpleNamespace(messages=MessageRepository(self.db), embeddings=self.embeddings,
                                 completed_turn=Mock(), index=Mock())
        settings = Settings(_env_file=None, openai_api_key='local-test', openai_model='local-test')
        research_settings = ResearchSettings(_env_file=None, dataset_id='gold', diagnostic_budget=1,
                                            significance_level=0.05)

        async def finish_research(state, config):
            context = {'skill_engine': {'selected': None}, 'context_source': 'empty', 'retrieved_message_ids': []}
            with repository.step(state['round_id'], 'END', state='completed',
                                 report_text='Original completed result') as conn:
                conn.execute('UPDATE research_runs SET context_json=?,manifest_json=? WHERE round_id=?',
                    (json.dumps(context), successful_repository().run('unused')['manifest_json'], state['round_id']))

        with (patch('backend.research_agent.service.SkillSettings', return_value=self.config),
              patch('backend.research_agent.service.build_research_graph',
                    return_value=SimpleNamespace(ainvoke=finish_research)),
              patch('backend.research_agent.skill_engine.engine.generate',
                    side_effect=RuntimeError('Skill generation unavailable')),
              self.assertLogs('aurum.trace', level='ERROR')):
            response = await run_research(ChatRequest(session_id='session', message='Evaluate momentum'),
                settings, llm=Model(), memory=memory, market=SimpleNamespace(latest=lambda: None),
                engine=self.quant, research_settings=research_settings)
        self.assertEqual(response.status, 'completed')
        self.assertEqual(response.reply, 'Original completed result')
        self.assertEqual(memory.messages.history('session')[-1]['content'], response.reply)
        failure = next(event for event in response.trace if event.stage == 'skill_generation')
        self.assertEqual(json.loads(failure.detail)['status'], 'failed')

    async def test_graph_persists_selection_and_passes_selected_procedure_to_planning(self):
        skill = self.add()
        repository = ResearchRepository(self.db)
        round_id = repository.create_run('session', 'Evaluate gold momentum', None, 'gold', 1, 0.05, 'user')

        class Arguments(BaseModel):
            model_config = ConfigDict(extra='forbid')

        manifest = DatasetManifest(dataset_id='gold', dataset_version='v1', source='test fixture',
            file_checksums={'test.csv': 'test-checksum'}, field_units={'close': 'USD'}, trading_calendar='test',
            coverage_start='2020-01-01', coverage_end='2025-12-31', universe_version='v1',
            previously_observed=False, evidence_kind='empirical')
        engine = SimpleNamespace(actions={name: Arguments for name in TOOLS}, engine_version='test-1',
                                 list_datasets=lambda: [manifest])
        memory = SimpleNamespace(build_context=AsyncMock(return_value={
            'retrieved_context': '', 'recent_history': '', 'context_source': 'empty', 'retrieved_message_ids': []}))
        captured = {}

        class PlanningReached(Exception):
            pass

        async def generate(schema, instructions, payload):
            if schema is ResearchPlan:
                return ResearchPlan(objective='Evaluate gold momentum', tasks=['Evaluate factor'])
            if schema is Selection:
                return Selection(skill_id=skill.skill_id, reason='Relevant approved procedure')
            if schema is Hypotheses:
                captured.update(payload)
                raise PlanningReached()
            raise AssertionError(schema)

        graph = build_research_graph(SimpleNamespace(generate=generate), None, repository, engine,
                                     memory=memory, skills=self.skills)
        with self.assertRaises(PlanningReached):
            await graph.ainvoke({'round_id': round_id})
        run = repository.run(round_id)
        self.assertEqual(run['next_node'], 'generate_hypotheses')
        self.assertEqual(captured['selected_skill']['skill_id'], skill.skill_id)
        self.assertIn(skill.instructions, captured['selected_skill']['content'])
        self.assertNotIn('candidates', captured)
        persisted = json.loads(run['context_json'])['skill_engine']
        self.assertEqual(persisted['selected'], captured['selected_skill'])

    async def test_diagnostic_loop_receives_skill_without_changing_action_budget(self):
        from backend.research_agent.execution_loop.react import run_react_loop
        spec = {
            'hypothesis_id': 'H1', 'mechanism': 'momentum', 'rationale': 'trend', 'factor': 'momentum',
            'factor_parameters': {}, 'signal_direction': 'positive', 'holding_period': 1,
            'execution_timing': {'signal_available_at': 'close', 'execution_price': 'next open',
                'delay_sessions': 1, 'rebalance_sessions': 1, 'tradability_policy': 'exclude halted',
                'missing_data_policy': 'exclude', 'return_label': 'next return'},
            'asset_universe': 'gold', 'transaction_costs': {'commission_bps': 1, 'slippage_bps': 1, 'tax_bps': 0},
            'benchmark': 'gold', 'evaluation_window': {'train_start': '2020-01-01', 'train_end': '2023-12-31',
                'test_start': '2024-01-01', 'test_end': '2025-12-31'},
            'primary_metric': '/metrics/score', 'primary_p_value': '/metrics/p_value',
            'required_actions': ['evaluate_factor', 'walk_forward'], 'relevant_data_fields': ['close'],
        }
        repository = ResearchRepository(self.db)
        round_id = repository.create_run('session', 'gold', None, 'gold', 1, 0.05, 'user')
        selected = {'skill_id': 'example', 'content': 'Approved procedural guidance'}
        with repository.step(round_id, 'research_diagnostics', current_hypothesis_id='H1') as conn:
            conn.execute('UPDATE research_runs SET context_json=? WHERE round_id=?',
                         (json.dumps({'skill_engine': {'selected': selected}}), round_id))
            conn.execute('''INSERT INTO factor_hypotheses
                (hypothesis_id,round_id,mechanism,rationale,factor_spec_json,spec_version,status)
                VALUES (?,?,?,?,?,1,'testing')''', ('H1', round_id, 'momentum', 'trend', json.dumps(spec)))
        model = SimpleNamespace(generate=AsyncMock(return_value=DiagnosticDecision(action='stop', parameters={}, reason='Enough')))
        engine = SimpleNamespace(actions={'lag_decay': SkillDraft})
        await run_react_loop({'round_id': round_id}, llm=model, engine=engine, repository=repository, report=AsyncMock())
        payload = model.generate.call_args.args[2]
        self.assertEqual(payload['selected_skill'], selected)
        self.assertEqual(payload['remaining_calls'], 1)
        self.assertEqual(repository.experiments('H1'), [])
        self.assertEqual(repository.run(round_id)['next_node'], 'submit_result')


if __name__ == '__main__':
    unittest.main()
