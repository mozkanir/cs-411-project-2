from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core_hr.payroll.models import PayrollRun, Payslip, RunStatus, SalaryComponent
from app.database import fold
from app.pagination import PageParams


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


# ---------- Components ----------

def components_of(db: Session, employee_id: int) -> list[SalaryComponent]:
    stmt = select(SalaryComponent).where(SalaryComponent.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(SalaryComponent.kind, SalaryComponent.id)).all())


def get_component(db: Session, component_id: int) -> SalaryComponent | None:
    return db.get(SalaryComponent, component_id)


def components_for_month(db: Session, year: int, month: int) -> list[SalaryComponent]:
    return list(db.scalars(select(SalaryComponent).where(or_(
        SalaryComponent.recurring.is_(True),
        and_(SalaryComponent.year == year, SalaryComponent.month == month),
    )).order_by(SalaryComponent.id)).all())


# ---------- Runs ----------

def get_run(db: Session, run_id: int) -> PayrollRun | None:
    return db.get(PayrollRun, run_id)


def find_run(db: Session, year: int, month: int) -> PayrollRun | None:
    return db.scalar(select(PayrollRun).where(PayrollRun.year == year, PayrollRun.month == month))


def list_runs(db: Session) -> list[PayrollRun]:
    return list(db.scalars(select(PayrollRun).order_by(PayrollRun.year.desc(), PayrollRun.month.desc())).all())


def delete_payslips(db: Session, run_id: int) -> None:
    db.execute(delete(Payslip).where(Payslip.run_id == run_id))


# ---------- Payslips ----------

def get_payslip(db: Session, payslip_id: int) -> Payslip | None:
    return db.get(Payslip, payslip_id)


def payslips_of_run(db: Session, run_id: int, params: PageParams | None = None, query: str | None = None):
    stmt = select(Payslip).where(Payslip.run_id == run_id)
    if query:
        like = f"%{fold(query)}%"
        stmt = stmt.where(or_(func.fold(Payslip.employee_name).like(like), func.fold(Payslip.employee_no).like(like)))
    stmt = stmt.order_by(func.fold(Payslip.employee_name), Payslip.id)
    if params is None:
        return list(db.scalars(stmt).all()), None
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    return list(db.scalars(stmt.offset(params.offset).limit(params.size)).all()), total


def approved_payslips_of(db: Session, employee_id: int) -> list[Payslip]:
    stmt = (select(Payslip).join(PayrollRun)
            .where(Payslip.employee_id == employee_id, PayrollRun.status == RunStatus.APPROVED)
            .order_by(PayrollRun.year.desc(), PayrollRun.month.desc()))
    return list(db.scalars(stmt).all())


def approved_costs_between(db: Session, first: tuple[int, int], last: tuple[int, int]):
    """Cost columns of the payslips of approved runs from month ``first`` to ``last`` (year, month), as rows."""
    index = PayrollRun.year * 12 + PayrollRun.month
    return db.execute(select(
        Payslip.employee_id, PayrollRun.year, PayrollRun.month, Payslip.gross, Payslip.overtime_pay,
        Payslip.bonuses, Payslip.benefits,
    ).join(PayrollRun).where(
        PayrollRun.status == RunStatus.APPROVED,
        index >= first[0] * 12 + first[1], index <= last[0] * 12 + last[1],
    )).all()
