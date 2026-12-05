from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class CompetencyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=2, max_length=50)
    description: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("name", "category", "description", mode="before")(_strip)


class CompetencyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    category: str | None = Field(default=None, min_length=2, max_length=50)
    description: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("name", "category", "description", mode="before")(_strip)


class CompetencyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str
    description: str | None


class LevelItem(BaseModel):
    """A competency with a proficiency level from 1 (beginner) to 5 (expert)."""

    competency_id: int
    level: int = Field(ge=1, le=5)


class LevelList(BaseModel):
    items: list[LevelItem] = Field(max_length=50)

    @model_validator(mode="after")
    def _unique(self):
        ids = [i.competency_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each competency can appear only once")
        return self


class LevelOut(BaseModel):
    competency_id: int
    competency_name: str
    category: str
    level: int
    level_name: str
    assessed_by_name: str | None = None
    assessed_at: datetime | None = None


class SkillGap(BaseModel):
    competency_id: int
    competency_name: str
    category: str
    required: int
    current: int
    gap: int  # required - current, 0 when the requirement is met
