"""Payroll (FR-CORE-10, FR-CORE-11, FR-CORE-12, NFR-REL-01).

- Payroll specialists define salary components (bonuses, benefits, deductions);
  the base salary comes from the employee's contract.
- A monthly run calculates a payslip for everyone who worked in the month, using
  their overtime and approved unpaid leave. The tax and social security rates from
  config.yaml are copied onto the run.
- A draft run can be recalculated or deleted. An approved run is locked.
- Creating, recalculating and approving a run are each one transaction: if anything
  fails, nothing is saved (NFR-REL-01).
- Payslips are visible to payroll and, once the run is approved, to the employee.
"""

import csv
import io
import json
import logging
from calendar import month_name
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.attendance import service as attendance
from app.core_hr.calendar import month_range, overlap, working_days
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.payroll import repository as repo
from app.core_hr.payroll.calculator import PayInput, Rates, SalaryPeriod, calculate, money
from app.core_hr.payroll.models import ComponentKind, PayrollRun, Payslip, RunStatus, SalaryComponent
from app.core_hr.payroll.schemas import ComponentCreate, PayslipCost, PayslipOut, PayslipSummary
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role

log = logging.getLogger(__name__)


def period_name(year: int, month: int) -> str:
    return f"{month_name[month]} {year}"


# ---------- Salary components (FR-CORE-10) ----------

def components(db: Session, employee_id: int) -> list[SalaryComponent]:
    employees.get(db, employee_id)
    return repo.components_of(db, employee_id)


def add_component(db: Session, actor, data: ComponentCreate) -> SalaryComponent:
    employee = employees.get(db, data.employee_id)
    if not employee.is_active:
        raise Conflict("A former employee cannot get new salary components")
    component = repo.add(db, SalaryComponent(**data.model_dump()))
    when = "every month" if data.recurring else period_name(data.year, data.month)
    audit.record(db, "payroll.component_added", actor, "employee", employee.id,
                 f"{data.kind}: {data.name}, {when}")  # the amount is not logged
    db.commit()
    return component


def delete_component(db: Session, actor, component_id: int) -> None:
    component = repo.get_component(db, component_id)
    if component is None:
        raise NotFound("Salary component not found")
    audit.record(db, "payroll.component_deleted", actor, "employee", component.employee_id,
                 f"{component.kind}: {component.name}")
    db.delete(component)
    db.commit()


# ---------- Runs (FR-CORE-11) ----------

def list_runs(db: Session) -> list[PayrollRun]:
    return repo.list_runs(db)


def get_run(db: Session, run_id: int) -> PayrollRun:
    run = repo.get_run(db, run_id)
    if run is None:
        raise NotFound("Payroll run not found")
    return run


def _rates(run: PayrollRun) -> Rates:
    return Rates(income_tax=run.income_tax_rate, social_security=run.social_security_rate,
                 overtime_multiplier=run.overtime_multiplier, standard_hours_per_day=run.standard_hours_per_day)


def _snapshot_rates(run: PayrollRun, settings: Settings) -> None:
    p = settings.payroll
    run.income_tax_rate = Decimal(str(p.income_tax_rate))
    run.social_security_rate = Decimal(str(p.social_security_rate))
    run.overtime_multiplier = Decimal(str(p.overtime_multiplier))
    run.standard_hours_per_day = Decimal(str(settings.working_time.standard_hours_per_day))


def _calculate(db: Session, settings: Settings, run: PayrollRun, actor) -> None:
    """Create the payslips of a run. All data is read in bulk, so a run takes a few queries (NFR-PERF-02)."""
    first, last = month_range(run.year, run.month)
    month_days = working_days(first, last)
    rates = _rates(run)

    staff = employees.employed_in(db, first, last)
    contracts = employees.contracts_in(db, first, last)
    overtime = attendance.overtime_by_employee(db, settings, run.year, run.month)
    unpaid = leave.unpaid_days_by_employee(db, run.year, run.month)
    extras: dict[int, list[SalaryComponent]] = {}
    for c in repo.components_for_month(db, run.year, run.month):
        extras.setdefault(c.employee_id, []).append(c)

    warnings, payslips = [], []
    for employee in staff:
        # The days this person was employed in the month.
        employed = overlap(employee.hire_date, employee.termination_date or last, first, last)
        periods = []
        for contract in contracts.get(employee.id, []):
            common = employed and overlap(contract.start_date, contract.end_date or last, *employed)
            if common:
                periods.append(SalaryPeriod(Decimal(contract.salary), working_days(*common)))
        periods = [p for p in periods if p.paid_days > 0]
        if not periods:
            warnings.append(f"{employee.employee_no} {employee.full_name}: no contract for this month, skipped")
            continue

        own = extras.get(employee.id, [])
        pick = lambda kind: [(c.name, c.amount) for c in own if c.kind == kind]  # noqa: E731
        result = calculate(PayInput(
            working_days=month_days, periods=periods,
            overtime_hours=Decimal(str(overtime.get(employee.id, 0))), unpaid_leave_days=unpaid.get(employee.id, 0),
            bonuses=pick(ComponentKind.BONUS), benefits=pick(ComponentKind.BENEFIT),
            deductions=pick(ComponentKind.DEDUCTION),
        ), rates)
        if result.net < 0:
            warnings.append(f"{employee.employee_no} {employee.full_name}: net pay is negative, check the deductions")

        payslips.append(Payslip(
            run_id=run.id, employee_id=employee.id, employee_no=employee.employee_no,
            employee_name=employee.full_name, department_name=employee.department.name,
            position_title=employee.position.title, working_days=month_days, paid_days=result.paid_days,
            overtime_hours=Decimal(str(overtime.get(employee.id, 0))), unpaid_leave_days=unpaid.get(employee.id, 0),
            monthly_salary=result.monthly_salary, base_pay=result.base_pay, overtime_pay=result.overtime_pay,
            bonuses=result.bonuses, benefits=result.benefits, unpaid_leave_deduction=result.unpaid_leave_deduction,
            gross=result.gross, income_tax=result.income_tax, social_security=result.social_security,
            deductions=result.deductions, net=result.net,
            lines=json.dumps([{"kind": c.kind, "name": c.name, "amount": str(money(c.amount))} for c in own]),
        ))

    db.add_all(payslips)
    run.employee_count = len(payslips)
    run.total_gross = sum((p.gross for p in payslips), Decimal(0))
    run.total_income_tax = sum((p.income_tax for p in payslips), Decimal(0))
    run.total_social_security = sum((p.social_security for p in payslips), Decimal(0))
    run.total_net = sum((p.net for p in payslips), Decimal(0))
    run.warnings = "\n".join(warnings) or None
    run.calculated_at, run.calculated_by_name = utcnow(), actor.full_name


def _atomic(db: Session, work):
    """Run ``work`` and commit, or roll everything back (NFR-REL-01)."""
    try:
        result = work()
        db.commit()
        return result
    except Exception:
        db.rollback()
        log.exception("Payroll operation failed and was rolled back")
        raise


def create_run(db: Session, settings: Settings, actor, year: int, month: int) -> PayrollRun:
    if date(year, month, 1) > date.today():
        raise ValidationFailed("Payroll cannot be run for a future month")
    if repo.find_run(db, year, month):
        raise Conflict(f"There is already a payroll run for {period_name(year, month)}")

    def work():
        run = PayrollRun(year=year, month=month, status=RunStatus.DRAFT)
        _snapshot_rates(run, settings)
        repo.add(db, run)
        _calculate(db, settings, run, actor)
        audit.record(db, "payroll.run_created", actor, "payroll_run", run.id,
                     f"{period_name(year, month)}: {run.employee_count} payslips")
        return run

    return _atomic(db, work)


def _draft(db: Session, run_id: int) -> PayrollRun:
    run = get_run(db, run_id)
    if run.status != RunStatus.DRAFT:
        raise Conflict("This payroll run is approved and locked")
    return run


def recalculate(db: Session, settings: Settings, actor, run_id: int) -> PayrollRun:
    """Calculate a draft run again, e.g. after attendance or salary changes."""
    run = _draft(db, run_id)

    def work():
        repo.delete_payslips(db, run.id)
        _snapshot_rates(run, settings)
        _calculate(db, settings, run, actor)
        audit.record(db, "payroll.run_recalculated", actor, "payroll_run", run.id,
                     f"{period_name(run.year, run.month)}: {run.employee_count} payslips")
        return run

    return _atomic(db, work)


def approve(db: Session, actor, run_id: int) -> PayrollRun:
    """Approve and lock a run; employees are told their payslip is ready."""
    run = _draft(db, run_id)
    if not run.employee_count:
        raise ValidationFailed("A payroll run without payslips cannot be approved")

    def work():
        run.status = RunStatus.APPROVED
        run.approved_at, run.approved_by_name = utcnow(), actor.full_name
        audit.record(db, "payroll.run_approved", actor, "payroll_run", run.id,
                     f"{period_name(run.year, run.month)}: net total {run.total_net}")
        payslips, _ = repo.payslips_of_run(db, run.id)
        bus.publish("payroll.approved", db=db, period=period_name(run.year, run.month),
                    recipients=[(p.employee.user_id, p.id) for p in payslips])
        return run

    return _atomic(db, work)


def delete_run(db: Session, actor, run_id: int) -> None:
    run = _draft(db, run_id)

    def work():
        repo.delete_payslips(db, run.id)
        audit.record(db, "payroll.run_deleted", actor, "payroll_run", run.id, period_name(run.year, run.month))
        db.delete(run)

    _atomic(db, work)


def approved_costs(db: Session, first: tuple[int, int], last: tuple[int, int]) -> list[PayslipCost]:
    """Gross pay, overtime pay, bonuses and benefits of every approved payslip from month ``first`` to
    ``last`` (year, month). Module 3 only shows these as totals of groups (NFR-PRV-08)."""
    return [PayslipCost(employee_id=eid, year=year, month=month, gross=gross, overtime_pay=overtime,
                        bonuses=bonuses, benefits=benefits)
            for eid, year, month, gross, overtime, bonuses, benefits in repo.approved_costs_between(db, first, last)]


# ---------- Payslips (FR-CORE-12) ----------

def _summary(p: Payslip) -> PayslipSummary:
    return PayslipSummary(id=p.id, run_id=p.run_id, year=p.run.year, month=p.run.month, employee_id=p.employee_id,
                          employee_no=p.employee_no, employee_name=p.employee_name,
                          department_name=p.department_name, gross=p.gross, net=p.net)


def _detail(p: Payslip) -> PayslipOut:
    run = p.run
    return PayslipOut(
        **_summary(p).model_dump(), status=run.status, position_title=p.position_title,
        working_days=p.working_days, paid_days=p.paid_days, overtime_hours=p.overtime_hours,
        unpaid_leave_days=p.unpaid_leave_days, monthly_salary=p.monthly_salary, base_pay=p.base_pay,
        overtime_pay=p.overtime_pay, bonuses=p.bonuses, benefits=p.benefits,
        unpaid_leave_deduction=p.unpaid_leave_deduction, income_tax=p.income_tax,
        social_security=p.social_security, deductions=p.deductions, lines=json.loads(p.lines),
        income_tax_rate=run.income_tax_rate, social_security_rate=run.social_security_rate,
        overtime_multiplier=run.overtime_multiplier,
    )


def run_payslips(db: Session, actor, run_id: int, params: PageParams, query: str | None = None):
    run = get_run(db, run_id)
    items, total = repo.payslips_of_run(db, run.id, params, query)
    if params.page == 1 and not query:  # viewing everyone's pay is audited once per run view (NFR-PRV-02)
        audit.record(db, "payroll.run_viewed", actor, "payroll_run", run.id, period_name(run.year, run.month))
        db.commit()
    return [_summary(p) for p in items], total


def my_payslips(db: Session, user) -> list[PayslipSummary]:
    employee = employees.get_own(db, user)
    return [_summary(p) for p in repo.approved_payslips_of(db, employee.id)]


def payslip(db: Session, user, payslip_id: int) -> PayslipOut:
    p = repo.get_payslip(db, payslip_id)
    if p is None:
        raise NotFound("Payslip not found")
    own = p.employee.user_id == user.id
    if own:
        if p.run.status != RunStatus.APPROVED:
            raise NotFound("Payslip not found")  # drafts are not shown to employees
    elif user.has_any_role(Role.PAYROLL):
        audit.record(db, "payslip.viewed", user, "employee", p.employee_id,
                     f"{period_name(p.run.year, p.run.month)} payslip")
        db.commit()
    else:
        raise PermissionDenied("You can only see your own payslips")
    return _detail(p)


def statutory_csv(db: Session, actor, run_id: int) -> tuple[str, str]:
    """Total income tax and social security per employee for the authorities (FR-CORE-12)."""
    run = get_run(db, run_id)
    payslips, _ = repo.payslips_of_run(db, run.id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["period", f"{run.year}-{run.month:02d}", "status", run.status])
    writer.writerow(["employee_no", "employee_name", "gross", "income_tax", "social_security", "total_withheld"])
    for p in payslips:
        writer.writerow([p.employee_no, p.employee_name, p.gross, p.income_tax, p.social_security,
                         p.income_tax + p.social_security])
    writer.writerow(["TOTAL", f"{len(payslips)} employee{"" if len(payslips) == 1 else "s"}", run.total_gross, run.total_income_tax,
                     run.total_social_security, run.total_income_tax + run.total_social_security])
    audit.record(db, "payroll.statutory_exported", actor, "payroll_run", run.id, period_name(run.year, run.month))
    db.commit()
    return f"statutory-report-{run.year}-{run.month:02d}.csv", out.getvalue()
