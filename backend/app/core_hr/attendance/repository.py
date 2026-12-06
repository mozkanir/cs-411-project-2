from datetime import date

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core_hr.attendance.models import AttendanceRecord, WorkArrangement


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def get_day(db: Session, employee_id: int, work_date: date) -> AttendanceRecord | None:
    return db.scalar(select(AttendanceRecord).where(
        AttendanceRecord.employee_id == employee_id, AttendanceRecord.work_date == work_date))


def between(db: Session, employee_id: int, start: date, end: date) -> list[AttendanceRecord]:
    stmt = select(AttendanceRecord).where(
        AttendanceRecord.employee_id == employee_id,
        AttendanceRecord.work_date >= start, AttendanceRecord.work_date <= end,
    )
    return list(db.scalars(stmt.order_by(AttendanceRecord.work_date)).all())


def get_arrangement(db: Session, employee_id: int) -> WorkArrangement | None:
    return db.scalar(select(WorkArrangement).where(WorkArrangement.employee_id == employee_id))


def all_between(db: Session, start: date, end: date) -> list[AttendanceRecord]:
    stmt = select(AttendanceRecord).where(AttendanceRecord.work_date >= start, AttendanceRecord.work_date <= end)
    return list(db.scalars(stmt).all())


def on_day(db: Session, employee_ids: list[int], work_date: date) -> list[AttendanceRecord]:
    return list(db.scalars(select(AttendanceRecord).where(
        AttendanceRecord.employee_id.in_(employee_ids), AttendanceRecord.work_date == work_date)).all())


def arrangements_of(db: Session, employee_ids: list[int]) -> list[WorkArrangement]:
    return list(db.scalars(select(WorkArrangement).where(WorkArrangement.employee_id.in_(employee_ids))).all())


def _worked_hours(db: Session):
    """Hours between check-in and check-out as an SQL expression (SQLite or PostgreSQL)."""
    if db.get_bind().dialect.name == "postgresql":
        return func.extract("epoch", AttendanceRecord.check_out - AttendanceRecord.check_in) / 3600
    return (func.julianday(AttendanceRecord.check_out) - func.julianday(AttendanceRecord.check_in)) * 24


def totals_between(db: Session, start: date, end: date, standard_hours: float):
    """Per employee: days present, worked hours and overtime hours, summed in the database."""
    hours = _worked_hours(db)
    overtime = case((hours > standard_hours, hours - standard_hours), else_=0)
    return db.execute(select(
        AttendanceRecord.employee_id, func.count(), func.coalesce(func.sum(hours), 0), func.sum(overtime),
    ).where(AttendanceRecord.work_date >= start, AttendanceRecord.work_date <= end)
        .group_by(AttendanceRecord.employee_id)).all()
