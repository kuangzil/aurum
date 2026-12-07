from backend.research_agent.storage.sqlite import MessageRepository
from backend.research_agent.storage.vectors import ChromaMemory


def rank_candidates(session_id: str, vector: list[float], candidates: list[dict],
                    messages: MessageRepository, vectors: ChromaMemory) -> list[dict]:
    for message in candidates:
        if message['embedding_status'] != 'indexed':
            vectors.upsert(message)
            messages.mark_indexed(message['message_id'], True)
    candidate_ids = [message['message_id'] for message in candidates]
    hits = vectors.search_candidates(session_id, vector, candidate_ids)
    by_id = {message['message_id']: message for message in candidates}
    return [dict(by_id[mid], bi_encoder_score=score) for mid, score in hits]
