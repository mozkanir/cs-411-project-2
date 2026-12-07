"""Strategic skill targets and role suggestions (FR-ANL-25, FR-ANL-26).

Everything else of skills intelligence is calculated from live data on every request (AD-22): the
competency levels, the required levels of positions and the trainings belong to the talent module.
What is stored here are decisions that need an owner and an audit trail (AD-23):

- a *skill target* is the future demand for a competency that HR or an executive sets, e.g. "15 people
  at Cloud & DevOps level 3 by the end of March", for the whole company or one department;
- a *role suggestion* records that HR or a manager pointed an employee to a role that fits their skills.
"""

from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SkillTarget(Base):
    __tablename__ = "skill_targets"
    __table_args__ = (UniqueConstraint("competency_id", "level", "department_id"),
                      CheckConstraint("level BETWEEN 1 AND 5"), CheckConstraint("people_needed > 0"))

    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"), index=True)
    level: Mapped[int] = mapped_column(Integer)                  # minimum level that counts
    people_needed: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date] = mapped_column(Date)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), index=True)  # None: company
    note: Mapped[str | None] = mapped_column(Text)
    created_by_name: Mapped[str] = mapped_column(String(200))


class RoleSuggestion(Base):
    __tablename__ = "role_suggestions"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    readiness: Mapped[int] = mapped_column(Integer)              # the person's readiness when suggested
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_name: Mapped[str] = mapped_column(String(200))
