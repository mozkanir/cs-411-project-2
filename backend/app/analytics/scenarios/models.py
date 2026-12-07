"""Workforce scenarios: what-if changes on top of a workforce plan (feature 3.2.5, FR-ANL-27…32).

A scenario is a decision proposal: HR or an executive describes changes (hires, reductions, a hiring
freeze, moving people between departments, pay raises, a pay adjustment toward peers, a one-off bonus, a
retention programme, a training) on top of a workforce plan, and an executive accepts or rejects it.
Like the workforce forecast, the simulated impact is never stored: it is calculated from live data on
every request (AD-15, AD-24). Only the proposal and the decision are stored (AD-25).
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime


class ScenarioStatus(StrEnum):
    DRAFT = "draft"          # being prepared; can be changed and simulated
    SUBMITTED = "submitted"  # waiting for an executive's decision; locked
    ACCEPTED = "accepted"    # an executive accepted it; can become a workforce plan
    REJECTED = "rejected"    # an executive rejected it; kept with the reason


class ChangeKind(StrEnum):
    HIRE = "hire"              # recruitment plan: more people in a department from a month
    REDUCE = "reduce"          # fewer people: by not replacing leavers or by layoffs
    FREEZE = "freeze"          # no new hires for some months
    TRANSFER = "transfer"      # restructuring: people (and their work) move to another department
    RAISE = "raise"            # a pay raise beyond the plan's
    PAY_EQUITY = "pay_equity"  # pay below the position's median lifted to a floor
    BONUS = "bonus"            # a one-off bonus
    RETENTION = "retention"    # a retention programme that changes attrition
    TRAINING = "training"      # people trained in a competency


class Scenario(Base):
    __tablename__ = "workforce_scenarios"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default=ScenarioStatus.DRAFT, index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("workforce_plans.id", ondelete="SET NULL"))  # None: approved
    horizon_months: Mapped[int] = mapped_column(Integer, default=12)
    revenue_growth_pct: Mapped[float | None] = mapped_column(Float)   # replaces the plan's objective when set
    salary_increase_pct: Mapped[float | None] = mapped_column(Float)  # replaces the plan's yearly raise when set
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_name: Mapped[str] = mapped_column(String(200))
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    submitted_by_name: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    decided_by_name: Mapped[str | None] = mapped_column(String(200))
    decision_note: Mapped[str | None] = mapped_column(Text)
    result_plan_id: Mapped[int | None] = mapped_column(ForeignKey("workforce_plans.id", ondelete="SET NULL"))

    changes: Mapped[list["ScenarioChange"]] = relationship(back_populates="scenario", lazy="selectin",
                                                           cascade="all, delete-orphan",
                                                           order_by="ScenarioChange.position")


class ScenarioChange(Base):
    """One change of a scenario. Which fields matter depends on the kind (see ``schemas.ChangeIn``)."""

    __tablename__ = "workforce_scenario_changes"

    scenario_id: Mapped[int] = mapped_column(ForeignKey("workforce_scenarios.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)          # order in the scenario
    kind: Mapped[str] = mapped_column(String(20))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))  # None: the whole company
    target_department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))  # transfers
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"))      # the role of new hires
    competency_id: Mapped[int | None] = mapped_column(ForeignKey("competencies.id"))  # trainings
    people: Mapped[int | None] = mapped_column(Integer)
    percent: Mapped[float | None] = mapped_column(Float)
    amount: Mapped[float | None] = mapped_column(Float)
    level: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str | None] = mapped_column(String(20))
    start_month: Mapped[str] = mapped_column(String(7))               # "2027-02"
    end_month: Mapped[str | None] = mapped_column(String(7))
    note: Mapped[str | None] = mapped_column(Text)

    scenario: Mapped[Scenario] = relationship(back_populates="changes")
