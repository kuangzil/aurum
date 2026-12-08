from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SkillSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / '.env', env_prefix='SKILL_', extra='ignore')
    directory: Path = Path(__file__).with_name('skills')
    bm25_top_k: int = Field(default=50, ge=1)
    bi_encoder_top_k: int = Field(default=10, ge=1)
    cross_encoder_top_k: int = Field(default=3, ge=1)
    min_similarity: float = Field(default=0.25, ge=-1, le=1)
    min_cross_score: float = 0.0
    generation_timeout_seconds: float = Field(default=15, gt=0, le=60)

    @model_validator(mode='after')
    def ordered_limits(self):
        if not self.bm25_top_k >= self.bi_encoder_top_k >= self.cross_encoder_top_k:
            raise ValueError('Skill Top-K values must be ordered BM25 >= bi-encoder >= cross-encoder')
        return self
