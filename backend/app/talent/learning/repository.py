from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.talent.learning.models import ACTIVE_ENROLLMENT, Enrollment, EnrollmentStatus, TrainingProgram


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def programs(db: Session, status: str | None = None) -> list[TrainingProgram]:
    stmt = select(TrainingProgram)
    if status:
        stmt = stmt.where(TrainingProgram.status == status)
    return list(db.scalars(stmt.order_by(TrainingProgram.start_date.is_(None), TrainingProgram.start_date,
                                         TrainingProgram.title)))


def get_program(db: Session, program_id: int) -> TrainingProgram | None:
    return db.get(TrainingProgram, program_id)


def get_enrollment(db: Session, enrollment_id: int) -> Enrollment | None:
    return db.get(Enrollment, enrollment_id)


def active_enrollment(db: Session, program_id: int, employee_id: int) -> Enrollment | None:
    return db.scalar(select(Enrollment).where(Enrollment.program_id == program_id, Enrollment.employee_id == employee_id,
                                              Enrollment.status.in_(ACTIVE_ENROLLMENT)))


def enrollments(db: Session, program_id: int | None = None, employee_ids: list[int] | None = None,
                status: str | None = None) -> list[Enrollment]:
    stmt = select(Enrollment)
    if program_id:
        stmt = stmt.where(Enrollment.program_id == program_id)
    if employee_ids is not None:
        stmt = stmt.where(Enrollment.employee_id.in_(employee_ids))
    if status:
        stmt = stmt.where(Enrollment.status == status)
    return list(db.scalars(stmt.order_by(Enrollment.created_at.desc(), Enrollment.id.desc()).limit(500)))


def seats_taken(db: Session, program_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Enrollment).where(
        Enrollment.program_id == program_id,
        Enrollment.status.in_((EnrollmentStatus.APPROVED, EnrollmentStatus.COMPLETED))))


def open_enrollments(db: Session, program_ids: list[int]) -> list[Enrollment]:
    """Requested and approved enrollments of the programs, without a limit (Module 3)."""
    if not program_ids:
        return []
    return list(db.scalars(select(Enrollment).where(
        Enrollment.program_id.in_(program_ids),
        Enrollment.status.in_((EnrollmentStatus.REQUESTED, EnrollmentStatus.APPROVED)))))
