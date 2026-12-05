from datetime import date

from sqlalchemy import select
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
