"""Workforce scenarios and their simulated impact (FR-ANL-27…32).

Like the forecast, a result holds only aggregates of groups: no field describes one person (NFR-PRV-08,
NFR-PRV-11). Pay figures of departments under ``min_group_size`` are ``None``.
"""

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.analytics.dashboard.schemas import Alert, Kpi

Kind = Literal["hire", "reduce", "freeze", "transfer", "raise", "pay_equity", "bonus", "retention", "training"]
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# ---------- Scenarios (FR-ANL-27) ----------

class ChangeIn(BaseModel):
    """One change. Fields by kind:

    - ``hire``: department_id or position_id, people, start_month; amount = monthly pay of a new person (optional)
    - ``reduce``: department_id, people, start_month, mode ``attrition`` (leavers are not replaced) or ``layoff``
    - ``freeze``: department_id (empty: company), start_month, end_month (empty: to the horizon end)
    - ``transfer``: department_id → target_department_id, people (empty: everyone), start_month
    - ``raise``: department_id (empty: company), percent, start_month
    - ``pay_equity``: department_id (empty: company), percent = the floor below the position's median, start_month
    - ``bonus``: department_id (empty: company), amount per person or percent of monthly pay, start_month
    - ``retention``: department_id (empty: company), percent change of attrition (e.g. −20), amount = cost a
      month, start_month, end_month
    - ``training``: department_id (empty: company), competency_id, level, people (most participants),
      amount = cost per participant, start_month
    """

    kind: Kind
    department_id: int | None = None
    target_department_id: int | None = None
    position_id: int | None = None
    competency_id: int | None = None
    people: int | None = Field(default=None, ge=1, le=10_000)
    percent: float | None = Field(default=None, ge=-90, le=100)
    amount: float | None = Field(default=None, ge=0, le=100_000_000)
    level: int | None = Field(default=None, ge=1, le=5)
    mode: Literal["attrition", "layoff"] | None = None
    start_month: str
    end_month: str | None = None
    note: str | None = Field(default=None, max_length=300)

    @field_validator("start_month", "end_month")
    @classmethod
    def _month(cls, value):
        if value is not None and not MONTH.match(value):
            raise ValueError("use a month like 2027-03")
        return value


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    plan_id: int | None = Field(default=None, description="Workforce plan to start from; empty: the approved plan")
    horizon_months: int = Field(default=12, ge=6, le=24)
    revenue_growth_pct: float | None = Field(default=None, ge=-50, le=200, description="Replaces the plan's")
    salary_increase_pct: float | None = Field(default=None, ge=0, le=200, description="Replaces the plan's raise")
    changes: list[ChangeIn] = Field(default=[], max_length=100)

    @field_validator("name", "description", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


class ChangeOut(ChangeIn):
    id: int | None = None
    label: str = Field(description="The change in words, e.g. \"Hire 3 Backend Developer in Backend from Mar 2027\"")
    department_name: str | None = None
    target_department_name: str | None = None
    position_title: str | None = None
    competency_name: str | None = None


class ScenarioOut(BaseModel):
    id: int
    name: str
    description: str | None
    status: Literal["draft", "submitted", "accepted", "rejected"]
    plan_id: int | None
    plan_name: str | None = Field(description="The plan it starts from (the approved one when plan_id is empty)")
    horizon_months: int
    revenue_growth_pct: float | None
    salary_increase_pct: float | None
    changes: list[ChangeOut]
    created_by_name: str
    created_at: datetime
    updated_at: datetime
    submitted_by_name: str | None
    submitted_at: datetime | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    result_plan_id: int | None
    result_plan_name: str | None = None
    can_edit: bool
    can_decide: bool


class DecisionIn(BaseModel):
    accept: bool
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


# ---------- Simulated impact (FR-ANL-28…31) ----------

class Basis(BaseModel):
    scenario_id: int | None
    name: str
    status: str | None
    plan_id: int | None
    plan_name: str | None = Field(description="None: the historical trend (no approved plan)")
    horizon_months: int
    months: list[str]
    revenue_growth_pct: float
    productivity_change_pct: float
    salary_increase_pct: float
    salary_increase_month: int
    employees: int
    min_group_size: int


class Impact(BaseModel):
    """The scenario against the baseline over the whole horizon (TRY; positive net = better)."""

    net: float
    verdict: Literal["better", "worse", "neutral"]
    labor_cost: float = Field(description="Change of recurring labor cost (pay and overtime pay)")
    one_off: float = Field(description="Change of one-off costs (hiring, severance, bonuses, trainings, programmes)")
    revenue_at_risk: float = Field(description="Change of revenue lost to unfilled work and vacancies")
    headcount_end: float
    exits: float
    exits_avoided: float = Field(description="Voluntary exits the scenario avoids (negative: adds)")
    overtime_per_person: float | None = Field(description="Change of overtime hours a month per person, horizon end")
    cost_per_avoided_exit: float | None = Field(description="Net cost of the scenario per avoided exit, when it costs")
    summary: str


class CostLine(BaseModel):
    key: str
    label: str
    baseline: float
    scenario: float


class ScenarioMonth(BaseModel):
    month: str
    baseline_headcount: float
    headcount: float
    demand: float
    baseline_exits: float
    exits: float
    hires: float
    layoffs: float
    baseline_cost: float
    cost: float
    one_off: float
    revenue: float | None
    baseline_revenue_at_risk: float
    revenue_at_risk: float
    baseline_overtime: float | None = Field(description="Overtime hours a month per person")
    overtime: float | None


class DepartmentImpact(BaseModel):
    department_id: int
    name: str
    parent_id: int | None
    depth: int
    current: int
    baseline_end: float
    end: float
    demand_end: float
    planned_seats: int
    baseline_exits: float
    exits: float
    baseline_attrition: float | None = Field(description="Exits a year in percent, baseline")
    attrition: float | None
    baseline_cost: float | None = Field(description="Labor and one-off costs over the horizon, baseline")
    cost: float | None
    baseline_overtime: float | None = Field(description="Overtime hours a month per person at the horizon end")
    overtime: float | None
    model_effect: float | None = Field(description="Change of voluntary attrition the model expects, percent")
    unfilled: float = Field(description="Person-months of unfilled work and vacancies, scenario minus baseline")
    changes: list[str] = []
    suppressed: bool
    flags: list[str] = []


class ChangeImpact(BaseModel):
    """What one change does on its own (the scenario with only this change against the baseline)."""

    index: int
    kind: str
    label: str
    headcount_end: float
    labor_cost: float | None
    one_off: float | None
    revenue_at_risk: float
    exits: float
    net: float | None
    people: int | None = Field(description="People directly affected, e.g. participants or pay adjustments")
    notes: list[str] = []
    suppressed: bool = False


class CompetencyImpact(BaseModel):
    name: str
    needed_before: int
    needed_after: int
    coverage_before: float | None
    coverage_after: float | None
    gap_people_before: int
    gap_people_after: int
    gap_levels_before: int
    gap_levels_after: int


class SkillsImpact(BaseModel):
    assessed: int
    suppressed: bool
    readiness_before: float | None
    readiness_after: float | None
    gap_people_before: int | None
    gap_people_after: int | None
    short_before: list[str]
    short_after: list[str]
    competencies: list[CompetencyImpact]
    trained: int


class Sensitivity(BaseModel):
    key: str
    assumption: str
    low_label: str
    high_label: str
    net_low: float
    net_high: float


class Method(BaseModel):
    """The measured inputs and business rules behind every figure."""

    history: str
    attrition_rate: float | None = Field(description="Exits a year in percent, company")
    voluntary_share: float = Field(description="Share of exits people chose, percent")
    cost_per_head: float | None
    revenue_per_employee: float | None
    lead_time_days: float
    fte_hours: float | None
    hiring_cost_months: float
    severance_months: float
    overtime_absorption: float
    unfilled_revenue_share: float
    overtime_multiplier: float
    model: bool = Field(description="An attrition model estimates behavioural effects")
    model_auc: float | None
    model_people: int


class SimulationResult(BaseModel):
    basis: Basis
    impact: Impact
    kpis: list[Kpi]
    costs: list[CostLine]
    months: list[ScenarioMonth]
    departments: list[DepartmentImpact]
    changes: list[ChangeImpact]
    interaction: float | None = Field(description="Net impact of the changes together minus their separate effects")
    skills: SkillsImpact | None
    sensitivity: list[Sensitivity]
    alerts: list[Alert]
    method: Method
    as_of: date
    generated_at: datetime


class ComparisonRow(BaseModel):
    scenario_id: int | None = Field(description="None: the baseline")
    name: str
    status: str | None
    changes: int
    headcount_end: float
    labor_cost: float | None
    one_off: float | None
    total_cost: float | None
    exits: float
    revenue_at_risk: float
    cost_share: float | None
    overtime: float | None
    readiness: float | None
    net: float
    best: list[str] = Field(default=[], description="Measures in which this row is the best")


class Comparison(BaseModel):
    plan_name: str | None
    horizon_months: int
    rows: list[ComparisonRow]
    note: str | None = None
