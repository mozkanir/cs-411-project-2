"""Organization structure: departments and positions (FR-CORE-04)."""

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Department(Base):
    """A unit of the organization. Departments form a hierarchy through ``parent_id``."""

    __tablename__ = "departments"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), index=True)


class Position(Base):
    """A job position in a department with a planned number of people (headcount)."""

    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("department_id", "title"),)

    title: Mapped[str] = mapped_column(String(120))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    grade: Mapped[str | None] = mapped_column(String(40))
    planned_headcount: Mapped[int] = mapped_column(default=1)
    description: Mapped[str | None] = mapped_column(Text)
