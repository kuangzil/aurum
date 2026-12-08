import asyncio

from backend.research_agent.context_build_up.bm25 import retrieve
from backend.research_agent.context_build_up.bi_encoder import rank_candidates
from backend.research_agent.context_build_up.cross_encoder import Reranker
from backend.research_agent.storage.sqlite import MessageRepository
from backend.research_agent.storage.vectors import ChromaMemory
from backend.trace import Reporter, TraceEvent


async def retrieve_history(query: str, session_id: str, exclude_id: str, vector: list[float],
                           messages: MessageRepository, vectors: ChromaMemory,
                           reranker: Reranker, report: Reporter) -> list[dict]:
    history = await asyncio.to_thread(messages.all_history, session_id, exclude_id)
    candidates = await asyncio.to_thread(retrieve, query, history)
    await report(TraceEvent(agent='research', stage='context_bm25',
                           detail=f'{len(history)} history chunks → {len(candidates)} BM25 candidates (max 50)'))
    if not candidates:
        return []

    dense = await asyncio.to_thread(rank_candidates, session_id, vector, candidates, messages, vectors)
    await report(TraceEvent(agent='research', stage='context_bi_encoder',
                           detail=f'{len(candidates)} BM25 candidates → {len(dense)} bi-encoder candidates (max 20)'))

    ranked = await asyncio.to_thread(reranker.rank, query, dense)
    await report(TraceEvent(agent='research', stage='context_cross_encoder',
                           detail=f'{len(dense)} bi-encoder candidates → {len(ranked)} history chunks (max 5)'))
    return ranked
