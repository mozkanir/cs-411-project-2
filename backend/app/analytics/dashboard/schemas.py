"""Response of the HR analytics dashboard (FR-ANL-01…08).

Every figure is an aggregate of a group; no field holds a value of one person (NFR-PRV-08).
A figure that would describe a group smaller than ``min_group_size`` is ``None`` and the
section is marked ``suppressed``.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "warning", "critical"]


class Scope(BaseModel):
    label: str
    department_id: int | None
    manager_scope: bool = Field(description="True when a manager sees their own organization")
    employees: int = Field(description="Active employees in the scope today")
    can_see_costs: bool = Field(description="Labor costs and revenue are shown (HR and executives)")
    min_group_size: int


class Period(BaseModel):
    months: list[str] = Field(description='Trend months, oldest first, e.g. "2026-01"')
    start: date
    end: date
    as_of: date


class Kpi(BaseModel):
    """A headline indicator with its comparison, target and a sparkline."""

    key: str
    label: str
    value: float | None
    unit: str = ""
    note: str | None = None
    previous: float | None = None
    compared_to: str | None = None
    better: Literal["up", "down", "none"] = "none"
    target: float | None = None
    status: Status | None = None
    suppressed: bool = False
    trend: list[float | None] = []


class MonthPoint(BaseModel):
    month: str
    headcount: int
    hires: int
    exits: int
    turnover_rate: float | None = Field(description="Rolling 12 months, in percent")
    absenteeism_rate: float | None
    overtime_per_employee: float | None
    worked_hours_per_day: float | None
    applications: int
    recruitment_hires: int
    labor_cost: float | None
    labor_cost_per_employee: float | None
    revenue: float | None
    revenue_per_employee: float | None


class Band(BaseModel):
    label: str
    count: int


class HeadcountSection(BaseModel):
    current: int
    planned: int
    vacant: int
    vacancy_rate: float | None
    hires: int
    exits: int
    net_change: int
    average_tenure_years: float | None
    average_age: float | None
    by_tenure: list[Band]
    by_age: list[Band]
    by_arrangement: list[Band]


class TurnoverSection(BaseModel):
    rate: float | None
    previous_rate: float | None
    exits: int
    retention_rate: float | None = Field(description="Share of the people employed 12 months ago who are still here")
    early_exit_share: float | None = Field(description="Share of exits within the first year of employment")
    reasons: list[Band]


class AbsenceSection(BaseModel):
    month: str | None
    rate: float | None
    previous_rate: float | None
    absence_leave_days: int | None
    unexcused_days: int | None
    planned_leave_days: int | None
    expected_days: int | None
    overtime_hours: float | None
    suppressed: bool = False


class FunnelStage(BaseModel):
    stage: str
    count: int
    rate: float | None = Field(description="Percent of the applications that reached this stage")


class RecruitmentSection(BaseModel):
    open_requisitions: int
    open_seats: int
    pending_requisitions: int
    applications: int
    hires: int
    internal_hire_share: float | None
    time_to_hire_days: float | None
    previous_time_to_hire_days: float | None
    time_to_fill_days: float | None
    applications_per_hire: float | None
    average_match_score: float | None
    hired_match_score: float | None
    funnel: list[FunnelStage]


class DepartmentCost(BaseModel):
    department_id: int
    name: str
    total: float | None
    per_employee: float | None
    suppressed: bool = False


class LaborCostSection(BaseModel):
    month: str | None = Field(description="The latest month with an approved payroll run")
    total: float | None
    previous_total: float | None
    per_employee: float | None
    overtime_share: float | None
    bonus_share: float | None
    period_total: float | None
    by_department: list[DepartmentCost]
    suppressed: bool = False


class ProductivitySection(BaseModel):
    revenue_period: float | None
    revenue_per_employee: float | None = Field(description="Last 12 months, per average employee")
    previous_revenue_per_employee: float | None
    labor_cost_to_revenue: float | None
    revenue_month: str | None
    worked_hours_per_day: float | None
    overtime_per_employee: float | None
    goal_cycle: str | None
    goal_attainment: float | None
    employees_with_goals: int
    average_rating: float | None
    rated_employees: int
    rating_distribution: list[Band]
    company_only: bool = Field(description="Revenue figures exist only for the whole company")
    suppressed: bool = False


class DepartmentRow(BaseModel):
    department_id: int
    name: str
    parent_id: int | None
    depth: int
    headcount: int
    planned: int
    vacancy_rate: float | None
    hires: int
    exits: int
    turnover_rate: float | None
    absenteeism_rate: float | None
    overtime_per_employee: float | None
    labor_cost_per_employee: float | None
    average_rating: float | None
    goal_attainment: float | None
    suppressed: bool
    flags: list[str] = Field(default=[], description="Indicators above their target")


class Alert(BaseModel):
    level: Literal["info", "warning", "critical"]
    indicator: str
    message: str
    department_id: int | None = None


class Targets(BaseModel):
    turnover_rate: float
    absenteeism_rate: float
    vacancy_rate: float
    time_to_hire_days: float
    overtime_hours_per_employee: float


class Dashboard(BaseModel):
    scope: Scope
    period: Period
    targets: Targets
    kpis: list[Kpi]
    trend: list[MonthPoint]
    headcount: HeadcountSection
    turnover: TurnoverSection
    absence: AbsenceSection
    recruitment: RecruitmentSection
    labor_cost: LaborCostSection | None
    productivity: ProductivitySection
    departments: list[DepartmentRow]
    alerts: list[Alert]
    generated_at: datetime
