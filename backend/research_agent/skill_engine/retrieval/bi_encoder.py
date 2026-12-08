import json
import math


def rank(query_vector: list[float], records: list[dict], limit: int, minimum: float) -> list[dict]:
    query_norm = math.sqrt(sum(value * value for value in query_vector))
    ranked = []
    for record in records:
        vector = json.loads(record['embedding_json'])
        norm = math.sqrt(sum(value * value for value in vector))
        similarity = sum(a * b for a, b in zip(query_vector, vector, strict=True)) / (query_norm * norm)
        if similarity >= minimum:
            ranked.append(dict(record, similarity=similarity))
    return sorted(ranked, key=lambda row: (-row['similarity'], row['skill_id']))[:limit]
