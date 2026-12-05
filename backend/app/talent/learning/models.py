"""Learning & development (FR-TAL-14, FR-TAL-15)."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ProgramStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class EnrollmentStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


ACTIVE_ENROLLMENT = (EnrollmentStatus.REQUESTED, EnrollmentStatus.APPROVED, EnrollmentStatus.COMPLETED)


class TrainingProgram(Base):
    __tablename__ = "training_programs"

    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(150))
    delivery: Mapped[str] = mapped_column(String(30), default="Online")
    start_date: Mapped[date | None] = mapped_column(Date)
    duration_hours: Mapped[int | None] = mapped_column(Integer)
    capacity: Mapped[int | None] = mapped_column(Integer)
    certificate_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=ProgramStatus.OPEN, index=True)

    competencies: Mapped[list["TrainingCompetency"]] = relationship(back_populates="program", lazy="selectin",
                                                                    cascade="all, delete-orphan")


class TrainingCompetency(Base):
    __tablename__ = "training_competencies"
    __table_args__ = (UniqueConstraint("program_id", "competency_id"),)

    program_id: Mapped[int] = mapped_column(ForeignKey("training_programs.id", ondelete="CASCADE"), index=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"), index=True)
    level_gained: Mapped[int] = mapped_column(Integer)  # the level a participant reaches

    program: Mapped[TrainingProgram] = relationship(back_populates="competencies")


class Enrollment(Base):
    __tablename__ = "enrollments"

    program_id: Mapped[int] = mapped_column(ForeignKey("training_programs.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    employee_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=EnrollmentStatus.REQUESTED, index=True)
    note: Mapped[str | None] = mapped_column(Text)
    decided_by_name: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]

    program: Mapped[TrainingProgram] = relationship(lazy="selectin")
