"""Performance & goal management (FR-TAL-09…12)."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class CycleStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class GoalKind(StrEnum):
    OKR = "okr"  # an objective measured by key results
    KPI = "kpi"  # one indicator with a target value


class ReviewStatus(StrEnum):
    SELF = "self_assessment"          # waiting for the employee
    MANAGER = "manager_assessment"    # waiting for the manager
    COMPLETED = "completed"


class Relationship(StrEnum):
    PEER = "peer"
    REPORT = "direct_report"
    MANAGER = "manager"


class FeedbackStatus(StrEnum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    DECLINED = "declined"


class NoteKind(StrEnum):
    RECOGNITION = "recognition"
    DEVELOPMENT = "development"


class ReviewCycle(Base):
    __tablename__ = "review_cycles"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default=CycleStatus.OPEN, index=True)


class Goal(Base):
    __tablename__ = "goals"

    cycle_id: Mapped[int] = mapped_column(ForeignKey("review_cycles.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(10))
    weight: Mapped[int] = mapped_column(Integer, default=1)
    target_value: Mapped[float | None] = mapped_column(Float)   # KPI
    current_value: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str | None] = mapped_column(String(30))
    created_by_name: Mapped[str] = mapped_column(String(200))

    key_results: Mapped[list["KeyResult"]] = relationship(back_populates="goal", lazy="selectin",
                                                          cascade="all, delete-orphan", order_by="KeyResult.id")


class KeyResult(Base):
    __tablename__ = "key_results"

    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    target: Mapped[float] = mapped_column(Float)
    current: Mapped[float] = mapped_column(Float, default=0)

    goal: Mapped[Goal] = relationship(back_populates="key_results")


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("cycle_id", "employee_id"),
                      CheckConstraint("self_rating IS NULL OR self_rating BETWEEN 1 AND 5"),
                      CheckConstraint("manager_rating IS NULL OR manager_rating BETWEEN 1 AND 5"))

    cycle_id: Mapped[int] = mapped_column(ForeignKey("review_cycles.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default=ReviewStatus.SELF, index=True)
    self_rating: Mapped[int | None] = mapped_column(Integer)
    self_comment: Mapped[str | None] = mapped_column(Text)
    self_submitted_at: Mapped[datetime | None]
    manager_rating: Mapped[int | None] = mapped_column(Integer)
    manager_comment: Mapped[str | None] = mapped_column(Text)
    manager_name: Mapped[str | None] = mapped_column(String(200))
    completed_at: Mapped[datetime | None]

    cycle: Mapped[ReviewCycle] = relationship(lazy="selectin")


class FeedbackRequest(Base):
    """A 360-degree feedback request; answers are shown only aggregated (NFR-PRV-06)."""

    __tablename__ = "feedback_requests"
    __table_args__ = (UniqueConstraint("review_id", "reviewer_id"),
                      CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5"))

    review_id: Mapped[int] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    relationship_: Mapped[str] = mapped_column("relationship", String(20))
    status: Mapped[str] = mapped_column(String(20), default=FeedbackStatus.PENDING)
    rating: Mapped[int | None] = mapped_column(Integer)
    strengths: Mapped[str | None] = mapped_column(Text)
    improvements: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None]

    review: Mapped[Review] = relationship(lazy="selectin")


class FeedbackNote(Base):
    """Continuous feedback outside review cycles (FR-TAL-12)."""

    __tablename__ = "feedback_notes"

    to_employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    from_name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
