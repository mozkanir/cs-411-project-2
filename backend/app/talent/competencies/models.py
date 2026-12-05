"""Competency catalog, required levels per position and assessed levels per employee (FR-TAL-13, AD-12).

Positions and employees belong to Core HR. They are referenced only by foreign key;
their data is read through Core HR services (AD-3).
"""

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

MIN_LEVEL, MAX_LEVEL = 1, 5
LEVEL_NAMES = {1: "Beginner", 2: "Basic", 3: "Competent", 4: "Advanced", 5: "Expert"}


class Competency(Base):
    __tablename__ = "competencies"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(50), index=True)
    description: Mapped[str | None] = mapped_column(Text)


class PositionCompetency(Base):
    __tablename__ = "position_competencies"
    __table_args__ = (UniqueConstraint("position_id", "competency_id"),
                      CheckConstraint("required_level BETWEEN 1 AND 5"))

    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"), index=True)
    required_level: Mapped[int] = mapped_column(Integer)


class EmployeeCompetency(Base):
    __tablename__ = "employee_competencies"
    __table_args__ = (UniqueConstraint("employee_id", "competency_id"),
                      CheckConstraint("level BETWEEN 1 AND 5"))

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"), index=True)
    level: Mapped[int] = mapped_column(Integer)
    assessed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    assessed_by_name: Mapped[str | None] = mapped_column(String(200))
