from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.platform.users.schemas import EMAIL_PATTERN, normalize_email
from app.talent.competencies.schemas import LevelItem, SkillGap
from app.talent.recruitment.models import InterviewStatus, PostingStatus, Recommendation, RequisitionStatus, Visibility


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Requisitions (FR-TAL-01) ----------

class RequisitionCreate(BaseModel):
    position_id: int
    seats: int = Field(default=1, ge=1, le=50)
    reason: str | None = Field(default=None, max_length=2000)
    hiring_manager_id: int | None = Field(default=None, description="Default: the requester's employee record")

    _strip = field_validator("reason", mode="before")(_strip)


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=2000, description="Required when rejecting")

    _strip = field_validator("note", mode="before")(_strip)


class RequisitionOut(BaseModel):
    id: int
    position_id: int
    position_title: str
    department_name: str
    seats: int
    filled: int
    reason: str | None
    status: RequisitionStatus
    hiring_manager_id: int | None
    hiring_manager_name: str | None
    requested_by_name: str
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime
    posting_id: int | None
    can_decide: bool


# ---------- Postings (FR-TAL-01, FR-TAL-02) ----------

class PostingCreate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=150, description="Default: the position title")
    description: str = Field(min_length=10, max_length=10000)
    location: str | None = Field(default=None, max_length=100)
    employment_type: str = Field(default="Full-time", max_length=30)
    visibility: Visibility = Visibility.BOTH
    closes_on: date | None = None

    _strip = field_validator("title", "description", "location", mode="before")(_strip)

    @field_validator("closes_on")
    @classmethod
    def _future(cls, value):
        if value and value < date.today():
            raise ValueError("The closing date cannot be in the past")
        return value


class PostingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=150)
    description: str | None = Field(default=None, min_length=10, max_length=10000)
    location: str | None = Field(default=None, max_length=100)
    employment_type: str | None = Field(default=None, max_length=30)
    visibility: Visibility | None = None
    closes_on: date | None = None

    _strip = field_validator("title", "description", "location", mode="before")(_strip)


class Requirement(BaseModel):
    competency_id: int
    competency_name: str
    level: int


class PublicPostingOut(BaseModel):
    """What everyone, also people outside the company, may see (NFR-SEC-05)."""

    id: int
    title: str
    department_name: str
    description: str
    location: str | None
    employment_type: str
    closes_on: date | None
    published_at: datetime
    requirements: list[Requirement]


class PostingOut(PublicPostingOut):
    requisition_id: int
    position_id: int
    visibility: Visibility
    status: PostingStatus
    seats: int
    filled: int
    stage_counts: dict[str, int]
    applied: bool = False  # set for the signed-in employee on the internal job board


# ---------- Applications (FR-TAL-02…04, FR-TAL-16) ----------

class InternalApplication(BaseModel):
    cover_letter: str | None = Field(default=None, max_length=5000)

    _strip = field_validator("cover_letter", mode="before")(_strip)


class StageMove(BaseModel):
    stage: str
    note: str | None = Field(default=None, max_length=2000)

    _strip = field_validator("note", mode="before")(_strip)


class SkillMatch(SkillGap):
    """One required competency and how well the applicant meets it."""


class ApplicationSummary(BaseModel):
    id: int
    posting_id: int
    posting_title: str
    full_name: str
    internal: bool
    match_score: float | None
    stage: str
    created_at: datetime
    stage_changed_at: datetime | None


class StageChangeOut(BaseModel):
    from_stage: str | None
    to_stage: str
    changed_by_name: str | None
    note: str | None
    created_at: datetime


class ScorecardOut(BaseModel):
    interviewer_id: int
    interviewer_name: str
    ratings: dict[str, int] | None
    recommendation: Recommendation | None
    comment: str | None
    submitted_at: datetime | None


class InterviewOut(BaseModel):
    id: int
    application_id: int
    applicant_name: str
    posting_title: str
    scheduled_at: datetime
    duration_minutes: int
    location: str | None
    status: InterviewStatus
    scorecards: list[ScorecardOut]
    average_rating: float | None


class ApplicationDetail(ApplicationSummary):
    requisition_id: int
    hiring_manager_name: str | None
    email: str
    phone: str | None
    cover_letter: str | None
    has_cv: bool
    employee_id: int | None
    skills: list[LevelItem]
    skill_match: list[SkillMatch]
    history: list[StageChangeOut]
    interviews: list[InterviewOut]
    next_stages: list[str]
    can_hire: bool
    anonymized: bool


class MyApplication(BaseModel):
    """An application as the applicant sees it: no score, scorecards or internal notes."""

    id: int
    posting_id: int
    posting_title: str
    department_name: str
    status: str
    status_label: str
    created_at: datetime
    updated_at: datetime
    upcoming_interview: datetime | None


# ---------- Interviews (FR-TAL-05) ----------

class InterviewCreate(BaseModel):
    scheduled_at: datetime
    duration_minutes: int = Field(default=60, ge=15, le=480)
    location: str | None = Field(default=None, max_length=200, description="Room or video link")
    interviewer_ids: list[int] = Field(min_length=1, max_length=6, description="User ids of the interviewers")

    _strip = field_validator("location", mode="before")(_strip)


class ScorecardSubmit(BaseModel):
    ratings: dict[str, int]
    recommendation: Recommendation
    comment: str | None = Field(default=None, max_length=3000)

    _strip = field_validator("comment", mode="before")(_strip)

    @field_validator("ratings")
    @classmethod
    def _range(cls, ratings):
        if any(not 1 <= value <= 5 for value in ratings.values()):
            raise ValueError("Ratings must be between 1 and 5")
        return ratings


class MyScorecard(BaseModel):
    interview: InterviewOut
    submitted: bool


# ---------- Hiring (FR-TAL-06, FR-TAL-16) ----------

class HireRequest(BaseModel):
    start_date: date
    manager_id: int | None = Field(default=None, description="Default: the requisition's hiring manager")
    work_email: str | None = Field(default=None, pattern=EMAIL_PATTERN, max_length=255,
                                   description="External hires only; default: the applicant's email")

    @field_validator("work_email")
    @classmethod
    def _email(cls, value):
        return normalize_email(value) if value else value


class HireResult(BaseModel):
    application_id: int
    employee_id: int
    employee_no: str | None
    internal: bool
    temporary_password: str | None


class RecruitmentSettings(BaseModel):
    stages: list[str]
    open_stages: list[str]
    scorecard_criteria: list[str]
    max_cv_mb: int


class Interviewer(BaseModel):
    """A colleague who can be invited to an interview: name and email only."""

    id: int
    full_name: str
    email: str


# ---------- For Module 3 (analytics) ----------

class ApplicationFact(BaseModel):
    """Recruitment facts of one application, without the applicant's personal data."""

    application_id: int
    requisition_id: int
    position_id: int
    internal: bool
    applied_at: datetime
    stage: str
    furthest_stage: str = Field(description="The furthest stage reached: an open stage or hired")
    hired_at: datetime | None
    match_score: float | None


class RequisitionFact(BaseModel):
    requisition_id: int
    position_id: int
    status: RequisitionStatus
    seats: int
    filled: int
    created_at: datetime
    decided_at: datetime | None
