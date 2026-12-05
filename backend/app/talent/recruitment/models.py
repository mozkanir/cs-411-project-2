"""Recruitment & applicant tracking (FR-TAL-01…06, FR-TAL-16).

Positions, employees and users belong to other modules; they are referenced only by
foreign key (AD-3). Names that are shown in lists are copied at the time of the
action (e.g. ``requested_by_name``) so lists need no cross-module joins.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

HIRED, REJECTED = "hired", "rejected"
FINAL_STAGES = (HIRED, REJECTED)


class RequisitionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CLOSED = "closed"


class Visibility(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"
    BOTH = "both"


class PostingStatus(StrEnum):
    PUBLISHED = "published"
    CLOSED = "closed"


class InterviewStatus(StrEnum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Recommendation(StrEnum):
    HIRE = "hire"
    NO_HIRE = "no_hire"


class JobRequisition(Base):
    __tablename__ = "job_requisitions"

    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    position_title: Mapped[str] = mapped_column(String(150))
    department_name: Mapped[str] = mapped_column(String(150))
    seats: Mapped[int] = mapped_column(Integer, default=1)
    filled: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default=RequisitionStatus.PENDING, index=True)
    hiring_manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    requested_by_name: Mapped[str] = mapped_column(String(200))
    decided_by_name: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)

    posting: Mapped["JobPosting | None"] = relationship(back_populates="requisition", lazy="selectin")


class JobPosting(Base):
    __tablename__ = "job_postings"

    requisition_id: Mapped[int] = mapped_column(ForeignKey("job_requisitions.id"), unique=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    title: Mapped[str] = mapped_column(String(150))
    department_name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(100))
    employment_type: Mapped[str] = mapped_column(String(30), default="Full-time")
    visibility: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20), default=PostingStatus.PUBLISHED, index=True)
    closes_on: Mapped[date | None] = mapped_column(Date)

    requisition: Mapped[JobRequisition] = relationship(back_populates="posting", lazy="selectin")


class Application(Base):
    """An application to a posting, by an external candidate or an employee (AD-11)."""

    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("posting_id", "applicant_user_id"),)

    posting_id: Mapped[int] = mapped_column(ForeignKey("job_postings.id"), index=True)
    applicant_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))  # set for internal applicants
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40))
    cover_letter: Mapped[str | None] = mapped_column(Text)
    skills: Mapped[str] = mapped_column(Text, default="[]")  # JSON: [{"competency_id": 1, "level": 3}]
    cv_storage_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    cv_filename: Mapped[str | None] = mapped_column(String(255))
    cv_content_type: Mapped[str | None] = mapped_column(String(100))
    match_score: Mapped[float | None] = mapped_column(Float, index=True)
    stage: Mapped[str] = mapped_column(String(30), index=True)
    stage_changed_at: Mapped[datetime | None]
    anonymized_at: Mapped[datetime | None]

    posting: Mapped[JobPosting] = relationship(lazy="selectin")

    @property
    def internal(self) -> bool:
        return self.employee_id is not None


class StageChange(Base):
    __tablename__ = "stage_changes"

    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    from_stage: Mapped[str | None] = mapped_column(String(30))
    to_stage: Mapped[str] = mapped_column(String(30))
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    changed_by_name: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)


class Interview(Base):
    __tablename__ = "interviews"

    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    scheduled_at: Mapped[datetime]
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    location: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=InterviewStatus.SCHEDULED)

    application: Mapped[Application] = relationship(lazy="selectin")
    scorecards: Mapped[list["Scorecard"]] = relationship(back_populates="interview", lazy="selectin",
                                                         cascade="all, delete-orphan")


class Scorecard(Base):
    """One interviewer's evaluation; created empty when the interview is scheduled (FR-TAL-05)."""

    __tablename__ = "scorecards"
    __table_args__ = (UniqueConstraint("interview_id", "interviewer_id"),)

    interview_id: Mapped[int] = mapped_column(ForeignKey("interviews.id", ondelete="CASCADE"), index=True)
    interviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    interviewer_name: Mapped[str] = mapped_column(String(200))
    ratings: Mapped[str | None] = mapped_column(Text)  # JSON: {"Communication": 4, ...}
    recommendation: Mapped[str | None] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None]

    interview: Mapped[Interview] = relationship(back_populates="scorecards")
