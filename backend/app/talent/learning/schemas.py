from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.talent.competencies.schemas import SkillGap
from app.talent.learning.models import EnrollmentStatus, ProgramStatus


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class ProgramCompetencyIn(BaseModel):
    competency_id: int
    level_gained: int = Field(ge=1, le=5)


class ProgramIn(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    description: str | None = Field(default=None, max_length=3000)
    provider: str | None = Field(default=None, max_length=150)
    delivery: str = Field(default="Online", max_length=30)
    start_date: date | None = None
    duration_hours: int | None = Field(default=None, ge=1, le=1000)
    capacity: int | None = Field(default=None, ge=1, le=1000)
    certificate_name: str | None = Field(default=None, max_length=200, description="Added to qualifications on completion")
    status: ProgramStatus = ProgramStatus.OPEN
    competencies: list[ProgramCompetencyIn] = Field(default_factory=list, max_length=10)

    _strip = field_validator("title", "description", "provider", "certificate_name", mode="before")(_strip)

    @model_validator(mode="after")
    def _unique(self):
        ids = [c.competency_id for c in self.competencies]
        if len(ids) != len(set(ids)):
            raise ValueError("Each competency can appear only once")
        return self


class ProgramCompetencyOut(BaseModel):
    competency_id: int
    competency_name: str
    level_gained: int


class ProgramOut(BaseModel):
    id: int
    title: str
    description: str | None
    provider: str | None
    delivery: str
    start_date: date | None
    duration_hours: int | None
    capacity: int | None
    seats_taken: int
    certificate_name: str | None
    status: ProgramStatus
    competencies: list[ProgramCompetencyOut]
    my_status: EnrollmentStatus | None = None


class EnrollmentRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)


class EnrollmentOut(BaseModel):
    id: int
    program_id: int
    program_title: str
    employee_id: int
    employee_name: str
    status: EnrollmentStatus
    note: str | None
    decided_by_name: str | None
    decided_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    can_decide: bool
    can_complete: bool
    can_cancel: bool


class Recommendation(BaseModel):
    program: ProgramOut
    closes: list[str]  # competencies the program improves, e.g. "Python 2 → 4"
    score: int  # number of gap levels the program closes


class GapReport(BaseModel):
    employee_id: int
    employee_name: str
    position_id: int
    position_title: str
    is_current_position: bool
    readiness: int  # percent of the required levels the employee already has
    gaps: list[SkillGap]
    recommendations: list[Recommendation]


class ProgramFact(BaseModel):
    """An open training program as Module 3 needs it: what it develops, its seats and who is enrolled."""

    program_id: int
    title: str
    start_date: date | None
    capacity: int | None
    seats_taken: int
    levels: dict[int, int] = Field(description="{competency_id: level a participant reaches}")
    requested: list[int] = Field(description="Employees whose enrollment waits for approval")
    approved: list[int] = Field(description="Employees approved to attend")
