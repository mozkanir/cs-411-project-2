"""Career & succession planning (FR-TAL-16, FR-TAL-17, FR-TAL-18)."""

from enum import StrEnum

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Potential(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Readiness(StrEnum):
    NOW = "ready_now"
    ONE_TWO_YEARS = "one_to_two_years"
    THREE_PLUS_YEARS = "three_plus_years"


class CareerPath(Base):
    __tablename__ = "career_paths"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(Text)

    steps: Mapped[list["CareerPathStep"]] = relationship(back_populates="path", lazy="selectin",
                                                         cascade="all, delete-orphan", order_by="CareerPathStep.step_no")


class CareerPathStep(Base):
    __tablename__ = "career_path_steps"
    __table_args__ = (UniqueConstraint("path_id", "position_id"),)

    path_id: Mapped[int] = mapped_column(ForeignKey("career_paths.id", ondelete="CASCADE"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    step_no: Mapped[int] = mapped_column(Integer)

    path: Mapped[CareerPath] = relationship(back_populates="steps")


class PotentialRating(Base):
    """A manager's view of an employee's potential; the latest one counts (history is kept)."""

    __tablename__ = "potential_ratings"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    potential: Mapped[str] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(Text)
    rated_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    rated_by_name: Mapped[str] = mapped_column(String(200))


class CriticalPosition(Base):
    __tablename__ = "critical_positions"

    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), unique=True)
    reason: Mapped[str | None] = mapped_column(Text)

    successors: Mapped[list["Successor"]] = relationship(back_populates="critical_position", lazy="selectin",
                                                         cascade="all, delete-orphan")


class Successor(Base):
    __tablename__ = "successors"
    __table_args__ = (UniqueConstraint("critical_position_id", "employee_id"),)

    critical_position_id: Mapped[int] = mapped_column(ForeignKey("critical_positions.id", ondelete="CASCADE"),
                                                      index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    readiness: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    nominated_by_name: Mapped[str] = mapped_column(String(200))

    critical_position: Mapped[CriticalPosition] = relationship(back_populates="successors")
