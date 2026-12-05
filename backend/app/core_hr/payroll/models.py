"""Salary components, payroll runs and payslips (FR-CORE-10, FR-CORE-11, FR-CORE-12).

Every amount that belongs to one person is stored encrypted (NFR-PRV-01). Run totals
are company-wide sums and are stored in plain form for reporting.
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core_hr.employees.models import Employee
from app.database import Base
from app.platform.privacy import EncryptedDecimal, EncryptedString

Money = Numeric(14, 2)


class ComponentKind(StrEnum):
    BONUS = "bonus"          # added to gross pay, taxed
    BENEFIT = "benefit"      # e.g. meal or transport allowance; added to gross pay, taxed
    DEDUCTION = "deduction"  # e.g. private pension; taken from net pay after tax


class RunStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"


class SalaryComponent(Base):
    """A bonus, benefit or deduction. Recurring ones apply every month; others only in one month."""

    __tablename__ = "salary_components"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(120))
    amount: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    recurring: Mapped[bool] = mapped_column(default=True)
    year: Mapped[int | None]
    month: Mapped[int | None]


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (UniqueConstraint("year", "month"),)

    year: Mapped[int]
    month: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.DRAFT, index=True)
    # The rates used, so an approved run can always be explained later.
    income_tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    social_security_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    overtime_multiplier: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    standard_hours_per_day: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    employee_count: Mapped[int] = mapped_column(default=0)
    total_gross: Mapped[Decimal] = mapped_column(Money, default=0)
    total_income_tax: Mapped[Decimal] = mapped_column(Money, default=0)
    total_social_security: Mapped[Decimal] = mapped_column(Money, default=0)
    total_net: Mapped[Decimal] = mapped_column(Money, default=0)
    warnings: Mapped[str | None] = mapped_column(Text)  # one per line, e.g. employees without a contract
    calculated_at: Mapped[datetime | None]
    calculated_by_name: Mapped[str | None] = mapped_column(String(200))
    approved_at: Mapped[datetime | None]
    approved_by_name: Mapped[str | None] = mapped_column(String(200))


class Payslip(Base):
    __tablename__ = "payslips"
    __table_args__ = (UniqueConstraint("run_id", "employee_id"),)

    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    # A snapshot of the employee at the time of the run.
    employee_no: Mapped[str] = mapped_column(String(20))
    employee_name: Mapped[str] = mapped_column(String(200))
    department_name: Mapped[str] = mapped_column(String(120))
    position_title: Mapped[str] = mapped_column(String(120))

    working_days: Mapped[int]
    paid_days: Mapped[int]
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    unpaid_leave_days: Mapped[int]

    monthly_salary: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    base_pay: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    overtime_pay: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    bonuses: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    benefits: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    unpaid_leave_deduction: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    gross: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    income_tax: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    social_security: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    deductions: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    net: Mapped[Decimal] = mapped_column(EncryptedDecimal(255))
    lines: Mapped[str] = mapped_column(EncryptedString(4000))  # JSON list of the components applied

    employee: Mapped[Employee] = relationship(lazy="selectin")
    run: Mapped[PayrollRun] = relationship(lazy="selectin")
