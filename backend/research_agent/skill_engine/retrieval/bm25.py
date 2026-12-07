from backend.research_agent.context_build_up.bm25 import terms
from backend.research_agent.skill_engine.storage.registry import Registry


def retrieve(registry: Registry, query: str, eligible_ids: list[str], limit: int) -> list[str]:
    tokens = terms(query)
    if not tokens or not eligible_ids:
        return []
    match = ' OR '.join(f'"{token}"' for token in dict.fromkeys(tokens))
    placeholders = ','.join('?' for _ in eligible_ids)
    with registry.db.connect() as conn:
        rows = conn.execute(f'''SELECT skill_id FROM skill_fts WHERE skill_fts MATCH ?
            AND skill_id IN ({placeholders}) ORDER BY bm25(skill_fts), skill_id LIMIT ?''',
            (match, *eligible_ids, limit)).fetchall()
    return [row['skill_id'] for row in rows]
