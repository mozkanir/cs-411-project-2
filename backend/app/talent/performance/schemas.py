from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.talent.performance.models import (
    CycleStatus,
    FeedbackStatus,
    GoalKind,
    NoteKind,
    Relationship,
    ReviewStatus,
)


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Cycles ----------

class CycleCreate(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    start_date: date
    end_date: date

    _strip = field_validator("name", mode="before")(_strip)

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date <= self.start_date:
            raise ValueError("The cycle must end after it starts")
        return self


class CycleOut(BaseModel):
    id: int
    name: str
    start_date: date
    end_date: date
    status: CycleStatus
    reviews: int
    completed: int


# ---------- Goals (FR-TAL-09) ----------

class KeyResultIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    target: float = Field(gt=0)
    current: float = Field(default=0, ge=0)

    _strip = field_validator("title", mode="before")(_strip)


class GoalCreate(BaseModel):
    cycle_id: int
    employee_id: int | None = Field(default=None, description="Default: the signed-in employee")
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    kind: GoalKind
    weight: int = Field(default=1, ge=1, le=100)
    target_value: float | None = Field(default=None, gt=0, description="KPI only")
    unit: str | None = Field(default=None, max_length=30)
    key_results: list[KeyResultIn] = Field(default_factory=list, max_length=10, description="OKR only")

    _strip = field_validator("title", "description", "unit", mode="before")(_strip)

    @model_validator(mode="after")
    def _shape(self):
        if self.kind == GoalKind.KPI and self.target_value is None:
            raise ValueError("A KPI needs a target value")
        if self.kind == GoalKind.OKR and not self.key_results:
            raise ValueError("An OKR needs at least one key result")
        return self


class GoalUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    weight: int | None = Field(default=None, ge=1, le=100)
    target_value: float | None = Field(default=None, gt=0)
    current_value: float | None = Field(default=None, ge=0, description="KPI progress")

    _strip = field_validator("title", "description", mode="before")(_strip)


class KeyResultUpdate(BaseModel):
    current: float = Field(ge=0)


class KeyResultOut(BaseModel):
    id: int
    title: str
    target: float
    current: float
    progress: int


class GoalOut(BaseModel):
    id: int
    cycle_id: int
    employee_id: int
    title: str
    description: str | None
    kind: GoalKind
    weight: int
    target_value: float | None
    current_value: float
    unit: str | None
    progress: int  # percent, capped at 100
    key_results: list[KeyResultOut]
    created_by_name: str
    can_edit: bool


# ---------- Reviews (FR-TAL-10) ----------

class Appraisal(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=5000)

    _strip = field_validator("comment", mode="before")(_strip)


class ReviewOut(BaseModel):
    id: int
    cycle_id: int
    cycle_name: str
    cycle_status: CycleStatus
    employee_id: int
    employee_name: str
    position_title: str
    status: ReviewStatus
    self_rating: int | None
    self_comment: str | None
    self_submitted_at: datetime | None
    manager_rating: int | None  # visible to the employee only when the review is completed
    manager_comment: str | None
    manager_name: str | None
    completed_at: datetime | None
    goal_progress: int | None
    feedback_requested: int
    can_self_assess: bool
    can_manager_assess: bool
    can_request_feedback: bool


# ---------- 360-degree feedback (FR-TAL-11, NFR-PRV-06) ----------

class FeedbackRequestCreate(BaseModel):
    reviewer_ids: list[int] = Field(min_length=1, max_length=10, description="Employee ids of the reviewers")


class FeedbackAnswer(BaseModel):
    rating: int = Field(ge=1, le=5)
    strengths: str | None = Field(default=None, max_length=3000)
    improvements: str | None = Field(default=None, max_length=3000)

    _strip = field_validator("strengths", "improvements", mode="before")(_strip)


class FeedbackTask(BaseModel):
    """A request the signed-in user was asked to answer."""

    id: int
    review_id: int
    reviewee_name: str
    cycle_name: str
    relationship: Relationship
    status: FeedbackStatus
    requested_at: datetime


class GroupResult(BaseModel):
    relationship: Relationship
    answers: int
    average_rating: float


class FeedbackResults(BaseModel):
    """Aggregated 360-degree results. Names are never included (NFR-PRV-06)."""

    reviewers_asked: list[str]
    answered: int
    threshold: int
    visible: bool
    average_rating: float | None
    groups: list[GroupResult]  # only groups with at least ``threshold`` answers
    strengths: list[str]
    improvements: list[str]


# ---------- Continuous feedback (FR-TAL-12) ----------

class NoteCreate(BaseModel):
    employee_id: int
    kind: NoteKind
    text: str = Field(min_length=3, max_length=2000)

    _strip = field_validator("text", mode="before")(_strip)


class NoteOut(BaseModel):
    id: int
    to_employee_id: int
    to_name: str
    from_name: str
    kind: NoteKind
    text: str
    created_at: datetime


class Colleague(BaseModel):
    employee_id: int
    full_name: str
    position_title: str
    department_name: str


class RatingFact(BaseModel):
    """A final rating and the day it became known, without names (Module 3)."""

    employee_id: int
    rating: int
    known_from: date
