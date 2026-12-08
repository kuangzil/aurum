from typing import Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.research_agent.storage.sqlite import utc_now


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class SkillDraft(Record):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=800)
    category: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(max_length=12)
    preconditions: dict[str, str | bool]
    required_tools: list[str] = Field(min_length=1, max_length=20)
    instructions: str = Field(min_length=1, max_length=12000)


class Skill(SkillDraft):
    skill_id: str = Field(default_factory=lambda: 'SKILL-' + uuid4().hex, pattern=r'^SKILL-[a-f0-9]{32}$')
    created_at: AwareDatetime = Field(default_factory=utc_now)
    status: Literal['candidate', 'active'] = 'candidate'
    source_round_id: str | None = None

    def metadata(self) -> dict:
        return self.model_dump(mode='json', exclude={'instructions'})

    def searchable_text(self) -> str:
        return '\n'.join([self.name, self.description, self.category, ' '.join(self.tags), self.instructions])

    def eligible(self, tools: set[str], facts: dict[str, str | bool]) -> bool:
        return set(self.required_tools).issubset(tools) and all(
            key in facts and facts[key] == value for key, value in self.preconditions.items())


class Selection(Record):
    skill_id: str | None
    reason: str


class Proposal(Record):
    skill: SkillDraft | None
    reason: str


class EvolutionOutcome(Record):
    status: Literal['candidate', 'skipped', 'failed']
    detail: str
    skill_id: str | None = None
