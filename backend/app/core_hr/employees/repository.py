from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core_hr.employees.models import (
    Contract,
    Employee,
    EmployeeDocument,
    EmploymentStatus,
    JobHistory,
    Qualification,
)
from app.database import fold
from app.pagination import PageParams


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)


# ---------- Employees ----------

def get(db: Session, employee_id: int) -> Employee | None:
    return db.get(Employee, employee_id)


def get_by_user(db: Session, user_id: int) -> Employee | None:
    return db.scalar(select(Employee).where(Employee.user_id == user_id))


def search(
    db: Session,
    params: PageParams,
    query: str | None = None,
    department_id: int | None = None,
    status: str | None = None,
    visible_to: int | None = None,
) -> tuple[list[Employee], int]:
    """Search employees. ``visible_to`` limits the result to that employee and their direct reports."""
    stmt = select(Employee)
    if query:
        like = f"%{fold(query)}%"
        full_name = func.fold(Employee.first_name + " " + Employee.last_name)
        stmt = stmt.where(or_(full_name.like(like), Employee.email.like(like), func.fold(Employee.employee_no).like(like)))
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if status:
        stmt = stmt.where(Employee.status == status)
    if visible_to is not None:
        stmt = stmt.where(or_(Employee.id == visible_to, Employee.manager_id == visible_to))

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = (func.fold(Employee.first_name), func.fold(Employee.last_name), Employee.id)
    items = db.scalars(stmt.order_by(*order).offset(params.offset).limit(params.size)).all()
    return list(items), total


def list_active(db: Session) -> list[Employee]:
    return list(db.scalars(select(Employee).where(Employee.status == EmploymentStatus.ACTIVE)).all())


def direct_reports(db: Session, employee_id: int) -> list[Employee]:
    return list(db.scalars(select(Employee).where(
        Employee.manager_id == employee_id, Employee.status == EmploymentStatus.ACTIVE,
    ).order_by(Employee.first_name, Employee.last_name)).all())


def count_direct_reports(db: Session, employee_id: int) -> int:
    return db.scalar(select(func.count()).where(
        Employee.manager_id == employee_id, Employee.status == EmploymentStatus.ACTIVE))


def count_active_by_position(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(Employee.position_id, func.count())
        .where(Employee.status == EmploymentStatus.ACTIVE)
        .group_by(Employee.position_id)
    ).all()
    return {position_id: count for position_id, count in rows}


def position_in_use(db: Session, position_id: int) -> bool:
    """True when any employee or job-history row refers to the position."""
    return bool(
        db.scalar(select(func.count()).where(Employee.position_id == position_id))
        or db.scalar(select(func.count()).where(JobHistory.position_id == position_id))
    )


def department_in_use(db: Session, department_id: int) -> bool:
    return bool(
        db.scalar(select(func.count()).where(Employee.department_id == department_id))
        or db.scalar(select(func.count()).where(JobHistory.department_id == department_id))
    )


def employed_between(db: Session, start, end) -> list[Employee]:
    """Employees who worked at least one day between ``start`` and ``end``."""
    return list(db.scalars(select(Employee).where(
        Employee.hire_date <= end,
        or_(Employee.termination_date.is_(None), Employee.termination_date >= start),
    ).order_by(Employee.id)).all())


def workforce_between(db: Session, start, end):
    """Employment facts (no personal data) of everyone who worked between ``start`` and ``end``, as rows."""
    return db.execute(select(
        Employee.id, Employee.department_id, Employee.position_id, Employee.manager_id, Employee.hire_date,
        Employee.termination_date, Employee.termination_reason, Employee.birth_date, Employee.status,
    ).where(
        Employee.hire_date <= end,
        or_(Employee.termination_date.is_(None), Employee.termination_date >= start),
    ).order_by(Employee.id)).all()


def contract_starts(db: Session):
    """(employee_id, start_date) of every contract; no salaries (Module 3)."""
    return db.execute(select(Contract.employee_id, Contract.start_date)).all()


def job_changes(db: Session):
    """(employee_id, start_date) of every job history entry that is not the hire (Module 3)."""
    return db.execute(select(JobHistory.employee_id, JobHistory.start_date).where(JobHistory.reason != "Hired")).all()


def by_ids(db: Session, ids) -> list[Employee]:
    return list(db.scalars(select(Employee).where(Employee.id.in_(list(ids)))).all())


def contracts_overlapping(db: Session, start, end) -> list[Contract]:
    return list(db.scalars(select(Contract).where(
        Contract.start_date <= end, or_(Contract.end_date.is_(None), Contract.end_date >= start),
    ).order_by(Contract.start_date)).all())


# ---------- Job history ----------

def job_history(db: Session, employee_id: int) -> list[JobHistory]:
    stmt = select(JobHistory).where(JobHistory.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(JobHistory.start_date.desc(), JobHistory.id.desc())).all())


def open_job_history(db: Session, employee_id: int) -> JobHistory | None:
    return db.scalar(select(JobHistory).where(JobHistory.employee_id == employee_id, JobHistory.end_date.is_(None)))


# ---------- Contracts ----------

def contracts(db: Session, employee_id: int) -> list[Contract]:
    stmt = select(Contract).where(Contract.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(Contract.start_date.desc(), Contract.id.desc())).all())


# ---------- Qualifications ----------

def qualifications(db: Session, employee_id: int) -> list[Qualification]:
    stmt = select(Qualification).where(Qualification.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(Qualification.obtained_on.desc(), Qualification.id.desc())).all())


def get_qualification(db: Session, employee_id: int, qualification_id: int) -> Qualification | None:
    return db.scalar(select(Qualification).where(
        Qualification.id == qualification_id, Qualification.employee_id == employee_id))


# ---------- Documents ----------

def documents(db: Session, employee_id: int) -> list[EmployeeDocument]:
    stmt = select(EmployeeDocument).where(EmployeeDocument.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(EmployeeDocument.created_at.desc(), EmployeeDocument.id.desc())).all())


def get_document(db: Session, employee_id: int, document_id: int) -> EmployeeDocument | None:
    return db.scalar(select(EmployeeDocument).where(
        EmployeeDocument.id == document_id, EmployeeDocument.employee_id == employee_id))
