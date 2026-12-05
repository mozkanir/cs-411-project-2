"""Gross-to-net calculation for one employee and one month (FR-CORE-11).

A pure function without database access, so every rule can be unit-tested.

    base pay        = monthly salary × paid days ÷ working days of the month
    overtime pay    = overtime hours × hourly rate × overtime multiplier
                      (hourly rate = monthly salary ÷ working days ÷ standard hours per day)
    unpaid leave    = unpaid leave days × daily rate (daily rate = monthly salary ÷ working days)
    gross           = base pay + overtime pay + bonuses + benefits − unpaid leave
    income tax      = gross × income tax rate
    social security = gross × social security rate
    net             = gross − income tax − social security − deductions
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Rates:
    income_tax: Decimal
    social_security: Decimal
    overtime_multiplier: Decimal
    standard_hours_per_day: Decimal


@dataclass
class SalaryPeriod:
    """A part of the month paid at one monthly salary (a contract can change mid-month)."""

    monthly_salary: Decimal
    paid_days: int


@dataclass
class PayInput:
    working_days: int
    periods: list[SalaryPeriod]
    overtime_hours: Decimal = Decimal(0)
    unpaid_leave_days: int = 0
    bonuses: list[tuple[str, Decimal]] = field(default_factory=list)
    benefits: list[tuple[str, Decimal]] = field(default_factory=list)
    deductions: list[tuple[str, Decimal]] = field(default_factory=list)


@dataclass
class PayResult:
    monthly_salary: Decimal
    paid_days: int
    base_pay: Decimal
    overtime_pay: Decimal
    bonuses: Decimal
    benefits: Decimal
    unpaid_leave_deduction: Decimal
    gross: Decimal
    income_tax: Decimal
    social_security: Decimal
    deductions: Decimal
    net: Decimal


def calculate(pay: PayInput, rates: Rates) -> PayResult:
    if pay.working_days <= 0 or not pay.periods:
        raise ValueError("A payslip needs working days and a salary")
    current = pay.periods[-1].monthly_salary  # the latest salary sets the hourly and daily rate
    paid_days = sum(p.paid_days for p in pay.periods)
    daily_rate = current / pay.working_days
    hourly_rate = daily_rate / rates.standard_hours_per_day

    base_pay = money(sum((p.monthly_salary * p.paid_days / pay.working_days for p in pay.periods), Decimal(0)))
    overtime_pay = money(Decimal(pay.overtime_hours) * hourly_rate * rates.overtime_multiplier)
    unpaid = money(daily_rate * min(pay.unpaid_leave_days, paid_days))
    bonuses = money(sum((a for _, a in pay.bonuses), Decimal(0)))
    benefits = money(sum((a for _, a in pay.benefits), Decimal(0)))
    deductions = money(sum((a for _, a in pay.deductions), Decimal(0)))

    gross = max(base_pay + overtime_pay + bonuses + benefits - unpaid, Decimal(0))
    income_tax = money(gross * rates.income_tax)
    social_security = money(gross * rates.social_security)
    net = gross - income_tax - social_security - deductions
    return PayResult(
        monthly_salary=money(current), paid_days=paid_days, base_pay=base_pay, overtime_pay=overtime_pay,
        bonuses=bonuses, benefits=benefits, unpaid_leave_deduction=unpaid, gross=gross,
        income_tax=income_tax, social_security=social_security, deductions=deductions, net=net,
    )
