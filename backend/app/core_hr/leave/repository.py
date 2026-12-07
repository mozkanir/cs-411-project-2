from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core_hr.employees.models import Employee
from app.core_hr.leave.models import LeaveRequest, LeaveStatus, LeaveType
from app.pagination import PageParams

ACTIVE_STATUSES = (LeaveStatus.PENDING, LeaveStatus.APPROVED)


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


# ---------- Types ----------

def count_types(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(LeaveType))


def list_types(db: Session, include_inactive: bool = True) -> list[LeaveType]:
    stmt = select(LeaveType).order_by(LeaveType.name)
    if not include_inactive:
        stmt = stmt.where(LeaveType.is_active.is_(True))
    return list(db.scalars(stmt).all())


def get_type(db: Session, type_id: int) -> LeaveType | None:
    return db.get(LeaveType, type_id)


def get_type_by_code(db: Session, code: str) -> LeaveType | None:
    return db.scalar(select(LeaveType).where(LeaveType.code == code))


# ---------- Requests ----------

def get(db: Session, request_id: int) -> LeaveRequest | None:
    return db.get(LeaveRequest, request_id)


def in_year(db: Session, employee_id: int, year: int, statuses=ACTIVE_STATUSES) -> list[LeaveRequest]:
    return list(db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.status.in_(statuses),
        LeaveRequest.start_date >= date(year, 1, 1),
        LeaveRequest.start_date <= date(year, 12, 31),
    )).all())


def overlapping(db: Session, employee_id: int, start: date, end: date) -> list[LeaveRequest]:
    return list(db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.status.in_(ACTIVE_STATUSES),
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    )).all())


def search(db: Session, params: PageParams, status: str | None = None, employee_id: int | None = None,
           manager_id: int | None = None, own_id: int | None = None) -> tuple[list[LeaveRequest], int]:
    """``manager_id`` limits the result to that manager's direct reports, plus ``own_id``'s own requests."""
    stmt = select(LeaveRequest).join(Employee, LeaveRequest.employee_id == Employee.id)
    if status:
        stmt = stmt.where(LeaveRequest.status == status)
    if employee_id:
        stmt = stmt.where(LeaveRequest.employee_id == employee_id)
    if manager_id is not None:
        stmt = stmt.where(or_(Employee.manager_id == manager_id, LeaveRequest.employee_id == own_id))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = (LeaveRequest.start_date.desc(), LeaveRequest.id.desc())
    items = db.scalars(stmt.order_by(*order).offset(params.offset).limit(params.size)).all()
    return list(items), total


def approved_unpaid_between(db: Session, start: date, end: date) -> list[LeaveRequest]:
    return list(db.scalars(select(LeaveRequest).join(LeaveType).where(
        LeaveRequest.status == LeaveStatus.APPROVED, LeaveType.paid.is_(False),
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    )).all())


def approved_between(db: Session, start: date, end: date):
    """Approved leave overlapping the period, with the type code, as rows."""
    return db.execute(select(
        LeaveRequest.employee_id, LeaveType.code, LeaveType.paid, LeaveRequest.start_date, LeaveRequest.end_date,
    ).join(LeaveType).where(
        LeaveRequest.status == LeaveStatus.APPROVED, LeaveRequest.start_date <= end, LeaveRequest.end_date >= start,
    )).all()


def on_leave(db: Session, employee_ids: list[int], day: date) -> list[LeaveRequest]:
    return list(db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id.in_(employee_ids), LeaveRequest.status == LeaveStatus.APPROVED,
        LeaveRequest.start_date <= day, LeaveRequest.end_date >= day)).all())


def pending_counts(db: Session, employee_ids: list[int]) -> dict[int, int]:
    rows = db.execute(select(LeaveRequest.employee_id, func.count()).where(
        LeaveRequest.employee_id.in_(employee_ids), LeaveRequest.status == LeaveStatus.PENDING,
    ).group_by(LeaveRequest.employee_id)).all()
    return {employee_id: count for employee_id, count in rows}
