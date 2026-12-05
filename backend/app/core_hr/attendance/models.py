"""Attendance records and work arrangements (FR-CORE-07, FR-CORE-09)."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Arrangement(StrEnum):
    ON_SITE = "on_site"
    REMOTE = "remote"
    HYBRID = "hybrid"
    FLEXIBLE = "flexible"


class AttendanceRecord(Base):
    """One working day of one employee: when they checked in and out (times in UTC)."""

    __tablename__ = "attendance_records"
    __table_args__ = (UniqueConstraint("employee_id", "work_date"),)

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    check_in: Mapped[datetime]
    check_out: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(200))
    corrected_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class WorkArrangement(Base):
    """The work arrangement of an employee; employees without a row work on site."""

    __tablename__ = "work_arrangements"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), unique=True)
    arrangement: Mapped[str] = mapped_column(String(20))
