import asyncio

from backend.market_data.repository import describe_observation
from backend.research_agent.storage.memory import time_sensitive
from backend.research_agent.storage.research import encode


async def context_build_up(state, *, memory, market, repository, report):
    run = repository.run(state['round_id'])
    context = await memory.build_context(run['session_id'], run['question'], run['user_message_id'], report)
    snapshot = await asyncio.to_thread(market.latest) if market is not None else None
    context['market_context'] = describe_observation(snapshot) if (
        time_sensitive(run['question']) or any(word in run['question'].lower() for word in ('gold', 'xau'))) else ''
    with repository.step(run['round_id'], 'intent', state='running') as conn:
        conn.execute('UPDATE research_runs SET context_json=? WHERE round_id=?', (encode(context), run['round_id']))
    return state
