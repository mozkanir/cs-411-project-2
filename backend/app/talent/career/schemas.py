from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.talent.career.models import Potential, Readiness
from app.talent.competencies.schemas import SkillGap


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Career paths (FR-TAL-16) ----------

class PathIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    position_ids: list[int] = Field(min_length=2, max_length=10, description="Positions in order, junior to senior")

    _strip = field_validator("name", "description", mode="before")(_strip)

    @field_validator("position_ids")
    @classmethod
    def _unique(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("A position can appear only once in a path")
        return ids


class PathStepOut(BaseModel):
    step_no: int
    position_id: int
    position_title: str
    department_name: str


class PathOut(BaseModel):
    id: int
    name: str
    description: str | None
    steps: list[PathStepOut]


class NextStep(BaseModel):
    path_name: str
    position_id: int
    position_title: str
    department_name: str
    readiness: int
    gaps: list[SkillGap]
    open_posting_id: int | None  # an open internal job for this position, if any


class CareerView(BaseModel):
    employee_id: int
    employee_name: str
    position_id: int
    position_title: str
    paths: list[PathOut]
    next_steps: list[NextStep]


# ---------- Talent review (FR-TAL-17) ----------

class PotentialIn(BaseModel):
    potential: Potential
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)


class NineBoxEntry(BaseModel):
    employee_id: int
    full_name: str
    position_title: str
    department_name: str
    performance: int | None  # latest final review rating, 1–5
    potential: Potential | None
    potential_rated_by: str | None
    box: int | None  # 1–9; 9 = high performance and high potential
    box_label: str | None
    high_potential: bool
    can_rate: bool


# ---------- Succession (FR-TAL-18) ----------

class CriticalIn(BaseModel):
    position_id: int
    reason: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("reason", mode="before")(_strip)


class SuccessorIn(BaseModel):
    employee_id: int
    readiness: Readiness
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)


class SuccessorOut(BaseModel):
    id: int
    employee_id: int
    full_name: str
    position_title: str
    readiness: Readiness
    performance: int | None
    potential: Potential | None
    note: str | None
    nominated_by_name: str
    created_at: datetime


class CriticalOut(BaseModel):
    id: int
    position_id: int
    position_title: str
    department_name: str
    reason: str | None
    incumbents: int
    successors: list[SuccessorOut]
    ready_now: int
    at_risk: bool  # no successor who is ready now
