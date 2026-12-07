"""Workforce plans: the business objectives behind the forecast (FR-ANL-09).

A plan holds what the company intends (revenue growth, productivity, pay raises and headcount
targets of departments). The forecast itself is never stored: it is calculated from live
data on every request, like the HR dashboard (AD-15, AD-19).
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime


class PlanStatus(StrEnum):
    DRAFT = "draft"        # being prepared by HR or an executive; can be edited
    APPROVED = "approved"  # approved by an executive; the forecast uses it by default; locked
    ARCHIVED = "archived"  # replaced by a newer approved plan; kept for reference


class WorkforcePlan(Base):
    __tablename__ = "workforce_plans"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    status: Mapped[str] = mapped_column(String(20), default=PlanStatus.DRAFT, index=True)
    horizon_months: Mapped[int] = mapped_column(Integer, default=12)
    revenue_growth_pct: Mapped[float] = mapped_column(Float, default=0)       # a year
    productivity_change_pct: Mapped[float] = mapped_column(Float, default=0)  # revenue per employee, a year
    salary_increase_pct: Mapped[float] = mapped_column(Float, default=0)      # once a year
    salary_increase_month: Mapped[int] = mapped_column(Integer, default=1)    # calendar month of the raise
    note: Mapped[str | None] = mapped_column(Text)
    created_by_name: Mapped[str | None] = mapped_column(String(200))
    approved_by_name: Mapped[str | None] = mapped_column(String(200))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    targets: Mapped[list["PlanTarget"]] = relationship(back_populates="plan", lazy="selectin",
                                                       cascade="all, delete-orphan", order_by="PlanTarget.id")


class PlanTarget(Base):
    """The headcount a department (its own people, without sub-departments) shall have at the horizon end."""

    __tablename__ = "workforce_plan_targets"
    __table_args__ = (UniqueConstraint("plan_id", "department_id"),)

    plan_id: Mapped[int] = mapped_column(ForeignKey("workforce_plans.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    headcount: Mapped[int] = mapped_column(Integer)

    plan: Mapped[WorkforcePlan] = relationship(back_populates="targets")
