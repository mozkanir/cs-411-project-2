"""Attrition model runs, risk scores and retention actions (FR-ANL-15…20).

A model run stores what was learned (coefficients, how well it predicts) and the risk of every
person employed on the day of the run. Scores are personal data derived from HR records: only the
active and the previous run keep them (for the change of a person's risk); older runs keep their
figures but lose their scores (data minimization, NFR-PRV-09). Retention actions are the decisions
HR and managers take on a risk; they are never shown to the employee.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, UTCDateTime


class RunStatus(StrEnum):
    ACTIVE = "active"      # the latest run: its scores are shown
    ARCHIVED = "archived"  # replaced by a newer run


class ActionStatus(StrEnum):
    PLANNED = "planned"
    DONE = "done"
    CANCELLED = "cancelled"


class AttritionModelRun(Base):
    __tablename__ = "attrition_model_runs"

    status: Mapped[str] = mapped_column(String(20), default=RunStatus.ACTIVE, index=True)
    as_of: Mapped[date] = mapped_column(Date)                    # the day whose risks were predicted
    training_start: Mapped[str] = mapped_column(String(7))        # first training month, "2025-12"
    training_end: Mapped[str] = mapped_column(String(7))
    horizon_months: Mapped[int] = mapped_column(Integer)
    rows: Mapped[int] = mapped_column(Integer)                    # person-months learned from
    exits: Mapped[int] = mapped_column(Integer)                   # voluntary exits among them
    people: Mapped[int] = mapped_column(Integer)
    scored: Mapped[int] = mapped_column(Integer)
    known_leavers: Mapped[int] = mapped_column(Integer, default=0)
    base_rate: Mapped[float] = mapped_column(Float)               # voluntary exits per person-month
    intercept: Mapped[float] = mapped_column(Float)
    coefficients: Mapped[str] = mapped_column(Text)               # JSON: [{key, coefficient, mean, std}]
    auc: Mapped[float | None] = mapped_column(Float)
    baseline_auc: Mapped[float | None] = mapped_column(Float)
    top_share: Mapped[float | None] = mapped_column(Float)
    calibration: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    holdout: Mapped[str | None] = mapped_column(Text)             # JSON
    note: Mapped[str | None] = mapped_column(Text)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0)
    trained_by_name: Mapped[str] = mapped_column(String(200))
    scores_deleted: Mapped[bool] = mapped_column(default=False)


class AttritionScore(Base):
    """The predicted risk of one person in one run, with the values and contributions of the features."""

    __tablename__ = "attrition_scores"
    __table_args__ = (UniqueConstraint("run_id", "employee_id"),)

    run_id: Mapped[int] = mapped_column(ForeignKey("attrition_model_runs.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    probability: Mapped[float] = mapped_column(Float)
    level: Mapped[str] = mapped_column(String(10), index=True)
    factors: Mapped[str] = mapped_column(Text)  # JSON: [[value, contribution], …] in the order of features.FEATURES


class RetentionAction(Base):
    __tablename__ = "retention_actions"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(30))
    note: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default=ActionStatus.PLANNED, index=True)
    risk: Mapped[float | None] = mapped_column(Float)            # the person's risk when the action was planned
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_name: Mapped[str] = mapped_column(String(200))
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    outcome: Mapped[str | None] = mapped_column(Text)
