"""Attrition risk, model runs and retention actions (FR-ANL-15…20).

The overview holds only aggregates (NFR-PRV-08). Individual risks (``PersonRisk``) are returned only
to HR and to a person's direct manager, never to the person themself or to executives (NFR-PRV-09).
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.analytics.dashboard.schemas import Alert, Band, Kpi


class ActionType(StrEnum):
    STAY_INTERVIEW = "stay_interview"
    WORKLOAD = "workload"
    WELLBEING = "wellbeing"
    COMPENSATION = "compensation"
    CAREER = "career"
    RECOGNITION = "recognition"
    FLEXIBILITY = "flexibility"
    OTHER = "other"


ACTION_LABELS = {
    ActionType.STAY_INTERVIEW: "Stay interview",
    ActionType.WORKLOAD: "Reduce workload and overtime",
    ActionType.WELLBEING: "Wellbeing conversation",
    ActionType.COMPENSATION: "Compensation review",
    ActionType.CAREER: "Career and development plan",
    ActionType.RECOGNITION: "Recognition",
    ActionType.FLEXIBILITY: "Flexible working",
    ActionType.OTHER: "Other",
}

Level = Literal["low", "medium", "high"]


# ---------- Model runs (FR-ANL-16, FR-ANL-18) ----------

class FeatureEffect(BaseModel):
    """What one feature does to the risk, for the whole company."""

    key: str
    label: str
    unit: str
    coefficient: float = Field(description="On the standardized feature: larger |value| = stronger factor")
    odds_ratio: float = Field(description="Change of the odds of leaving for the step below")
    step_label: str
    direction: Literal["raises", "lowers"]
    average: float = Field(description="Average value in the training data")
    action: str
    people: int | None = Field(None, description="People in the scope at medium or high risk for whom this is the main factor")


class CalibrationBin(BaseModel):
    label: str
    predicted: float
    actual: int
    rows: int


class Holdout(BaseModel):
    """Backtest: a model trained without the last months predicted who would leave in them."""

    period: str
    people: int
    exits: int
    predicted: float
    auc: float | None
    baseline_auc: float | None
    captured: int = Field(description="Leavers among the 20 % with the highest predicted risk")
    top_share: float | None


class ModelRunOut(BaseModel):
    id: int
    status: Literal["active", "archived"]
    as_of: date
    trained_at: datetime
    trained_by_name: str
    training_period: str
    horizon_months: int
    rows: int
    exits: int
    people: int
    scored: int
    known_leavers: int
    auc: float | None = Field(description="Cross-validated area under the ROC curve")
    baseline_auc: float | None = Field(description="The same for the department exit rates")
    top_share: float | None = Field(description="Share of exits among the 20 % of person-months with the highest risk")
    holdout: Holdout | None
    calibration: list[CalibrationBin]
    features: list[FeatureEffect]
    note: str | None
    duration_seconds: float
    age_days: int
    stale: bool
    has_scores: bool


# ---------- Overview (FR-ANL-17) ----------

class RiskScope(BaseModel):
    label: str
    department_id: int | None
    manager_scope: bool
    employees: int = Field(description="People in the scope with a risk score")
    min_group_size: int
    can_see_people: bool = Field(description="HR (everyone in scope) or a manager (direct reports)")
    can_train: bool


class DepartmentRisk(BaseModel):
    department_id: int
    name: str
    parent_id: int | None
    depth: int
    people: int
    expected_exits: float | None
    predicted_rate: float | None = Field(description="Expected voluntary exits ÷ people, percent")
    past_rate: float | None = Field(description="Voluntary exits of the last 12 months ÷ average headcount, percent")
    high: int | None
    medium: int | None
    main_factor: str | None
    open_actions: int | None
    suppressed: bool
    flags: list[str] = []


class ActionSummary(BaseModel):
    planned: int
    overdue: int
    done: int
    cancelled: int
    high_risk_without_action: int | None


class SinceRun(BaseModel):
    """How the model has done since an earlier run: who has left since, and what it had predicted."""

    as_of: date
    left: int
    flagged: int = Field(description="Of them, rated medium or high risk in that run")
    expected: float = Field(description="Exits the run expected in the same time")


class RiskOverview(BaseModel):
    scope: RiskScope
    model: ModelRunOut | None
    kpis: list[Kpi]
    distribution: list[Band]
    departments: list[DepartmentRisk]
    drivers: list[FeatureEffect]
    alerts: list[Alert]
    actions: ActionSummary | None
    since: SinceRun | None
    generated_at: datetime


# ---------- People (FR-ANL-18) ----------

class Factor(BaseModel):
    key: str
    label: str
    text: str
    contribution: float = Field(description="Change of the log-odds against an average person; > 0 raises the risk")


class ActionOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    department_name: str
    action_type: ActionType
    action_label: str
    note: str | None
    due_date: date
    status: Literal["planned", "done", "cancelled"]
    overdue: bool
    risk: float | None
    created_by_name: str
    created_at: datetime
    completed_at: datetime | None
    outcome: str | None
    can_edit: bool


class PersonRisk(BaseModel):
    employee_id: int
    full_name: str
    employee_no: str | None
    position_title: str
    department_id: int
    department_name: str
    tenure_years: float
    probability: float = Field(description="Probability of a voluntary exit within the horizon, percent")
    level: Level
    previous_probability: float | None
    factors: list[Factor] = Field(description="The main reasons, strongest first")
    high_performer: bool
    critical_role: str | None
    open_action: ActionOut | None


class Suggestion(BaseModel):
    action_type: ActionType
    label: str
    reason: str


class ScorePoint(BaseModel):
    as_of: date
    probability: float
    level: Level


class PersonRiskDetail(PersonRisk):
    all_factors: list[Factor]
    suggestions: list[Suggestion]
    history: list[ScorePoint]
    actions: list[ActionOut]
    model_as_of: date
    horizon_months: int


class PeoplePage(BaseModel):
    items: list[PersonRisk]
    total: int
    page: int
    size: int
    scope_label: str
    leaving: int = Field(description="People in the scope who have already resigned (not scored)")


# ---------- Retention actions (FR-ANL-19) ----------

class ActionIn(BaseModel):
    employee_id: int
    action_type: ActionType
    due_date: date
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


class ActionUpdate(BaseModel):
    status: Literal["planned", "done", "cancelled"] | None = None
    due_date: date | None = None
    note: str | None = Field(default=None, max_length=1000)
    outcome: str | None = Field(default=None, max_length=1000)
