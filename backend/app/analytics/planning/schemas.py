"""Workforce plans and the workforce forecast (FR-ANL-09…14).

Like the dashboard, the forecast holds only aggregates of groups; no field describes one
person (NFR-PRV-08). Pay figures of departments under ``min_group_size`` are ``None``.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.analytics.dashboard.schemas import Alert, Kpi

# ---------- Plans (FR-ANL-09) ----------


class TargetIn(BaseModel):
    department_id: int
    headcount: int = Field(ge=0, le=100_000, description="Own people of the department at the horizon end")


class PlanIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    horizon_months: int = Field(default=12, ge=6, le=24)
    revenue_growth_pct: float = Field(default=0, ge=-50, le=200, description="Revenue growth a year")
    productivity_change_pct: float = Field(default=0, ge=-50, le=100,
                                           description="Change of revenue per employee a year")
    salary_increase_pct: float = Field(default=0, ge=0, le=200, description="Pay raise once a year")
    salary_increase_month: int = Field(default=1, ge=1, le=12, description="Calendar month of the raise")
    note: str | None = Field(default=None, max_length=500)
    targets: list[TargetIn] = Field(default=[], max_length=200)

    @field_validator("name", "note", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


class TargetOut(BaseModel):
    department_id: int
    department_name: str
    headcount: int
    current: int = Field(description="Own active people of the department today")


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    status: Literal["draft", "approved", "archived"]
    horizon_months: int
    revenue_growth_pct: float
    productivity_change_pct: float
    salary_increase_pct: float
    salary_increase_month: int
    note: str | None
    targets: list[TargetOut]
    created_by_name: str | None
    approved_by_name: str | None
    approved_at: datetime | None
    updated_at: datetime


# ---------- Forecast (FR-ANL-10…14) ----------


class ForecastScope(BaseModel):
    label: str
    department_id: int | None
    company: bool
    employees: int = Field(description="People employed in the scope today")
    min_group_size: int


class Assumptions(BaseModel):
    """What the forecast is based on: the objectives and the figures measured in the history period."""

    basis: Literal["plan", "trend"] = Field(description="An approved or chosen plan, or the historical trend")
    plan_id: int | None
    plan_name: str | None
    plan_status: str | None
    horizon_months: int
    history: str = Field(description='The history period, e.g. "2025-12 – 2026-11"')
    revenue_growth_pct: float
    productivity_change_pct: float
    salary_increase_pct: float
    salary_increase_month: int
    attrition_rate: float | None = Field(description="Expected exits a year, in percent of headcount")
    past_hires_per_month: float
    time_to_hire_days: float | None
    lead_time_days: float = Field(description="Days from approving a requisition to an accepted offer")
    availability: float | None = Field(description="Share of working time not lost to leave or absence, percent")
    cost_per_head: float | None = Field(description="Monthly gross pay per person without one-off bonuses")
    revenue_per_employee: float | None = Field(description="Monthly revenue per employee in the history period")
    interval: float = Field(description="Probability that the headcount without new hires stays in its range")


class ForecastMonth(BaseModel):
    month: str
    forecast: bool = Field(description="False for history months (actual figures)")
    headcount: float | None = Field(description="Actual headcount at month end (history months)")
    hires: int | None = Field(description="Actual hires (history months)")
    exits: int | None = Field(description="Actual exits (history months)")
    supply: float | None = Field(description="Headcount without new requisitions")
    supply_low: float | None
    supply_high: float | None
    demand: float | None = Field(description="Headcount required by the business objectives")
    plan: float | None = Field(description="Headcount if the hiring plan is carried out")
    new_hires: float | None = Field(description="Hires the plan needs in the month, beyond committed ones")
    committed_hires: int | None = Field(description="People who have signed and start in the month")
    expected_exits: float | None
    available_fte: float | None = Field(description="Plan headcount × availability of the calendar month")
    capacity_hours: float | None
    labor_cost: float | None = Field(description="Gross pay: approved payroll (history) or forecast with the plan")
    labor_cost_no_hiring: float | None
    revenue: float | None = Field(description="Business figures (history) or revenue forecast")
    labor_cost_share: float | None


class DepartmentForecast(BaseModel):
    department_id: int
    name: str
    parent_id: int | None
    depth: int
    current: int
    target: int | None = Field(description="Headcount target of the plan, if any")
    demand_end: float
    supply_end: float
    plan_end: float
    planned_seats: int
    expected_exits: float
    new_hires: float
    committed_hires: int
    open_seats: int = Field(description="Seats of approved, unfilled requisitions")
    uncovered_hires: float = Field(description="New hires not yet covered by open requisitions")
    hires_per_month: float
    past_hires_per_month: float
    attrition_rate: float | None
    overtime_fte: float | None = Field(description="Overtime of the recent months in full-time equivalents")
    cost_per_head: float | None
    cost_end: float | None = Field(description="Monthly gross pay at the horizon end, with the plan")
    start_recruiting_by: date | None
    suppressed: bool
    flags: list[str] = []


class ExitBacktest(BaseModel):
    """The exit forecast checked against the past: the rate of the year before predicted the last year."""

    period: str
    predicted: float
    actual: int
    error_pct: float | None


class Forecast(BaseModel):
    scope: ForecastScope
    assumptions: Assumptions
    history_months: list[str]
    forecast_months: list[str]
    kpis: list[Kpi]
    months: list[ForecastMonth]
    departments: list[DepartmentForecast]
    recommendations: list[Alert]
    backtest: ExitBacktest | None
    as_of: date
    generated_at: datetime
