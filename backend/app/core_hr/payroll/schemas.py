from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core_hr.payroll.models import ComponentKind, RunStatus


# ---------- Components (FR-CORE-10) ----------

class ComponentCreate(BaseModel):
    employee_id: int
    kind: ComponentKind
    name: str = Field(min_length=2, max_length=120)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2, description="Monthly amount")
    recurring: bool = True
    year: int | None = Field(default=None, ge=2000, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)

    @field_validator("name", mode="before")
    @classmethod
    def _strip(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _period(self):
        if not self.recurring and not (self.year and self.month):
            raise ValueError("A one-time component needs a year and a month")
        if self.recurring:
            self.year = self.month = None
        return self


class ComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    kind: ComponentKind
    name: str
    amount: Decimal
    recurring: bool
    year: int | None
    month: int | None


# ---------- Runs (FR-CORE-11) ----------

class RunCreate(BaseModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    year: int
    month: int
    status: RunStatus
    income_tax_rate: Decimal
    social_security_rate: Decimal
    overtime_multiplier: Decimal
    standard_hours_per_day: Decimal
    employee_count: int
    total_gross: Decimal
    total_income_tax: Decimal
    total_social_security: Decimal
    total_net: Decimal
    warnings: list[str] = []
    calculated_at: datetime | None
    calculated_by_name: str | None
    approved_at: datetime | None
    approved_by_name: str | None

    @field_validator("warnings", mode="before")
    @classmethod
    def _lines(cls, value):
        if isinstance(value, str):
            return [line for line in value.splitlines() if line]
        return value or []


# ---------- Payslips (FR-CORE-12) ----------

class PayslipLine(BaseModel):
    kind: ComponentKind
    name: str
    amount: Decimal


class PayslipSummary(BaseModel):
    id: int
    run_id: int
    year: int
    month: int
    employee_id: int
    employee_no: str
    employee_name: str
    department_name: str
    gross: Decimal
    net: Decimal


class PayslipOut(PayslipSummary):
    status: RunStatus
    position_title: str
    working_days: int
    paid_days: int
    overtime_hours: Decimal
    unpaid_leave_days: int
    monthly_salary: Decimal
    base_pay: Decimal
    overtime_pay: Decimal
    bonuses: Decimal
    benefits: Decimal
    unpaid_leave_deduction: Decimal
    income_tax: Decimal
    social_security: Decimal
    deductions: Decimal
    lines: list[PayslipLine]
    income_tax_rate: Decimal
    social_security_rate: Decimal
    overtime_multiplier: Decimal


class PayslipCost(BaseModel):
    """The cost of one approved payslip, without names (Module 3 analytics aggregates these)."""

    employee_id: int
    year: int
    month: int
    gross: Decimal
    overtime_pay: Decimal
    bonuses: Decimal
    benefits: Decimal
