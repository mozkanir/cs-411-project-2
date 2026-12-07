"""Skills and talent intelligence (FR-ANL-21…26).

The overview, the heatmap, the competency table, the department table, the bench of roles and the
skill targets are aggregates; figures of groups under ``min_group_size`` are ``None`` (NFR-PRV-08).
Names appear only in matches, a person's opportunities and the experts of a competency, which are
returned to HR (everyone in scope) and to a direct manager (their direct reports) (NFR-PRV-10).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.analytics.dashboard.schemas import Alert, Kpi

Band = Literal["ready_now", "ready_soon", "develop"]
TargetStatus = Literal["met", "on_track", "behind", "overdue"]


# ---------- Overview (FR-ANL-21, FR-ANL-22) ----------

class SkillScope(BaseModel):
    label: str
    department_id: int | None
    manager_scope: bool
    employees: int = Field(description="Active people in the scope")
    min_group_size: int
    can_see_people: bool = Field(description="HR (everyone in scope) or a manager (direct reports)")
    can_manage_targets: bool
    can_see_roles: bool = Field(description="Bench of roles across the company: HR and executives")


class DataQuality(BaseModel):
    """What the figures are based on: assessed people and how current their levels are."""

    people: int
    assessed: int
    assessed_rate: float | None
    stale: int = Field(description="Assessed people whose latest assessment is older than stale_months")
    stale_months: int
    competencies: int
    positions_with_requirements: int
    last_assessed: date | None


class HeatColumn(BaseModel):
    competency_id: int
    name: str
    category: str


class HeatCell(BaseModel):
    needed: int
    met: int | None
    coverage: float | None
    gap_levels: int | None
    suppressed: bool = False


class HeatRow(BaseModel):
    department_id: int
    name: str
    depth: int
    people: int
    cells: list[HeatCell | None] = Field(description="One per column; None when nobody here needs the competency")


class Heatmap(BaseModel):
    columns: list[HeatColumn]
    rows: list[HeatRow]


class CompetencyRow(BaseModel):
    competency_id: int
    name: str
    category: str
    needed: int = Field(description="People in the scope whose role requires the competency")
    met: int | None
    coverage: float | None = Field(description="Share of them who reach the required level, percent")
    gap_people: int | None
    gap_levels: int | None
    average: float | None = Field(description="Average level of the people who need it")
    required_average: float | None
    experts: int | None = Field(description="People in the scope at the expert level")
    experts_at_risk: int | None = Field(description="Experts with a high attrition risk (3.2.3); None without a model")
    trainings: list[str] = Field(description="Open trainings that develop the competency")
    in_training: int | None = Field(description="People with a gap who are enrolled in such a training")
    target: str | None = Field(description="Status of the strategic target for the competency, if any")
    flags: list[str] = Field(default_factory=list,
                             description="shortage, thin_bench, experts_at_risk, no_training, target_behind")
    suppressed: bool = False


class DepartmentSkills(BaseModel):
    department_id: int
    name: str
    parent_id: int | None
    depth: int
    people: int
    assessed: int
    readiness: float | None
    fully_ready: float | None = Field(description="Share of people who meet every requirement of their role, percent")
    gap_people: int | None
    gap_levels: int | None
    top_gap: str | None = Field(description="The competency with the most missing levels")
    suppressed: bool
    flags: list[str] = Field(default_factory=list)


class TrainingImpact(BaseModel):
    program_id: int
    title: str
    start_date: date | None
    seats_left: int | None
    develops: list[str] = Field(description='e.g. "Python → 4"')
    gap_levels: int | None = Field(description="Gap levels it would close in the scope")
    people: int | None = Field(description="People in the scope it would help")
    enrolled: int | None = Field(description="People in the scope requested or approved")


class Recommendation(BaseModel):
    kind: Literal["training", "new_program", "mentoring", "internal", "hire", "assess"]
    title: str
    text: str
    impact: int | None = Field(None, description="Gap levels closed or people concerned, to rank the actions")
    competency_id: int | None = None
    program_id: int | None = None
    position_id: int | None = None
    department_id: int | None = None


class TargetOut(BaseModel):
    id: int
    competency_id: int
    competency_name: str
    level: int
    people_needed: int
    due_date: date
    department_id: int | None
    department_name: str
    note: str | None
    created_by_name: str
    created_at: datetime
    have: int = Field(description="People at the level today")
    in_training: int = Field(description="People below it, enrolled in a training that reaches it")
    close: int = Field(description="People one level below, not in training")
    remaining: int = Field(description="Needed − have − in training: to develop otherwise or to hire")
    progress: float
    status: TargetStatus
    can_edit: bool


class SkillsOverview(BaseModel):
    scope: SkillScope
    data: DataQuality
    kpis: list[Kpi]
    heatmap: Heatmap
    competencies: list[CompetencyRow]
    departments: list[DepartmentSkills]
    trainings: list[TrainingImpact]
    recommendations: list[Recommendation]
    targets: list[TargetOut]
    alerts: list[Alert]
    risk_model: bool = Field(description="An attrition model is active (experts at risk can be counted)")
    generated_at: datetime


# ---------- Competency detail ----------

class LevelCount(BaseModel):
    level: int
    everyone: int = Field(description="People in the scope with this level")
    needed: int = Field(description="Of them, people whose role requires the competency")


class PersonChip(BaseModel):
    employee_id: int
    full_name: str
    position_title: str
    department_name: str
    level: int
    required: int | None
    risk: Literal["low", "medium", "high"] | None = Field(None, description="HR only")


class CompetencyDepartment(BaseModel):
    department_id: int
    name: str
    needed: int
    met: int | None
    coverage: float | None
    experts: int | None
    suppressed: bool


class CompetencyDetail(BaseModel):
    row: CompetencyRow
    description: str | None
    distribution: list[LevelCount] | None
    departments: list[CompetencyDepartment]
    trainings: list[TrainingImpact]
    targets: list[TargetOut]
    experts: list[PersonChip] = Field(description="Visible people at the expert level")
    furthest_below: list[PersonChip] = Field(description="Visible people with the largest gap in it")
    names_visible: bool


# ---------- Roles and matching (FR-ANL-23) ----------

class Requirement(BaseModel):
    competency_id: int
    name: str
    level: int


class RoleBench(BaseModel):
    position_id: int
    title: str
    department_id: int
    department_name: str
    grade: str | None
    requirements: int
    planned: int
    filled: int
    vacant: int
    requisition_seats: int = Field(description="Seats of approved requisitions not filled yet")
    critical: bool
    without_ready_successor: bool
    internal_posting_id: int | None
    candidates: int = Field(description="People who could move into the role (everyone except its holders)")
    ready_now: int
    ready_soon: int
    best_readiness: int | None


class GapItem(BaseModel):
    competency_id: int
    name: str
    required: int
    current: int


class Match(BaseModel):
    employee_id: int
    full_name: str
    employee_no: str | None
    position_title: str
    department_name: str
    readiness: int
    band: Band
    gap_levels: int
    gaps: list[GapItem]
    rating: int | None
    potential: str | None
    on_path: bool = Field(description="The role is one of the next two steps of a career path from their position")
    successor: str | None = Field(description="Readiness when nominated as a successor for this (critical) role")
    risk: Literal["low", "medium", "high"] | None = Field(None, description="Attrition risk level, HR only")
    trainings: list[str] = Field(description="Open trainings that close some of the gaps")
    suggested_on: date | None


class RoleMatches(BaseModel):
    role: RoleBench
    requirements: list[Requirement]
    items: list[Match]
    total: int
    scope_label: str


# ---------- A person's opportunities (FR-ANL-24) ----------

class Strength(BaseModel):
    competency_id: int
    name: str
    level: int
    required: int | None


class RoleFit(BaseModel):
    position_id: int
    title: str
    department_name: str
    readiness: int
    band: Band
    gap_levels: int
    gaps: list[GapItem]
    on_path: bool
    vacant: int
    critical: bool
    internal_posting_id: int | None


class TrainingOption(BaseModel):
    program_id: int
    title: str
    start_date: date | None
    seats_left: int | None
    closes: list[str] = Field(description='e.g. "Python 2 → 4"')
    for_role: str
    status: Literal["requested", "approved"] | None = None


class SuggestionOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    position_id: int
    position_title: str
    readiness: int
    note: str | None
    created_by_name: str
    created_at: datetime


class PersonSkills(BaseModel):
    employee_id: int
    full_name: str
    employee_no: str | None
    position_id: int
    position_title: str
    department_name: str
    assessed_on: date | None
    current: RoleFit
    strengths: list[Strength]
    roles: list[RoleFit]
    trainings: list[TrainingOption]
    mentor_for: list[str] = Field(description="Short competencies in the company the person could teach")
    rating: int | None
    potential: str | None
    risk: Literal["low", "medium", "high"] | None = Field(None, description="HR only")
    suggestions: list[SuggestionOut]


# ---------- Writes (FR-ANL-25, FR-ANL-26) ----------

def _strip(value):
    return (value.strip() or None) if isinstance(value, str) else value


class TargetIn(BaseModel):
    competency_id: int
    level: int = Field(ge=1, le=5)
    people_needed: int = Field(ge=1, le=100_000)
    due_date: date
    department_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)


class SuggestionIn(BaseModel):
    employee_id: int
    position_id: int
    note: str | None = Field(default=None, max_length=1000)

    _strip = field_validator("note", mode="before")(_strip)
