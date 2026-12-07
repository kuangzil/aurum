from backend.research_agent.skill_engine.config import SkillSettings
from backend.research_agent.skill_engine.retrieval import bi_encoder, bm25
from backend.research_agent.skill_engine.retrieval.cross_encoder import CrossEncoderRanker
from backend.research_agent.skill_engine.schema import Skill
from backend.research_agent.skill_engine.storage.registry import Registry


class Pipeline:
    def __init__(self, registry: Registry, reranker: CrossEncoderRanker, config: SkillSettings):
        self.registry, self.reranker, self.config = registry, reranker, config

    def retrieve(self, query: str, tools: set[str], facts: dict[str, str | bool],
                 *, include_candidates: bool = False) -> list[dict]:
        self.registry.sync()
        records = {row['skill_id']: row for row in self.registry.records()
                   if (include_candidates or row['status'] == 'active')
                   and Skill.model_validate_json(row['record_json']).eligible(tools, facts)}
        if not records or not query.strip():
            return []
        config = self.config
        lexical = bm25.retrieve(self.registry, query, list(records), config.bm25_top_k)
        vector = self.registry.embeddings.embed([query])[0]
        dense = len(lexical) < config.bi_encoder_top_k
        pool = list(records.values()) if dense else [records[sid] for sid in lexical]
        shortlist = bi_encoder.rank(vector, pool, config.bi_encoder_top_k, config.min_similarity)
        if not dense and len(shortlist) < min(config.bi_encoder_top_k, len(records)):
            dense = True
            shortlist = bi_encoder.rank(vector, list(records.values()), config.bi_encoder_top_k, config.min_similarity)
        ranked = self.reranker.rank(query, shortlist, config.cross_encoder_top_k, config.min_cross_score)
        # Explicit MVP fallback: lexical matches may exist but have poor semantic relevance.
        if not ranked and not dense:
            shortlist = bi_encoder.rank(vector, list(records.values()), config.bi_encoder_top_k, config.min_similarity)
            ranked = self.reranker.rank(query, shortlist, config.cross_encoder_top_k, config.min_cross_score)
        return [dict(Skill.model_validate_json(row['record_json']).metadata(),
                     similarity=row['similarity'], cross_score=row['cross_score']) for row in ranked]
