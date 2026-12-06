from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.core_hr.attendance.models import Arrangement


class AttendanceDay(BaseModel):
    id: int
    work_date: date
    check_in: datetime
    check_out: datetime | None
    worked_hours: float | None = Field(description="None while the employee is still checked in")
    overtime_hours: float
    note: str | None
    corrected: bool


class AttendanceMonth(BaseModel):
    employee_id: int
    full_name: str
    year: int
    month: int
    standard_hours_per_day: float
    days_present: int
    worked_hours: float
    overtime_hours: float
    days: list[AttendanceDay]


class TodayStatus(BaseModel):
    work_date: date
    checked_in: bool
    checked_out: bool
    day: AttendanceDay | None
    arrangement: Arrangement


class AttendanceCorrection(BaseModel):
    """HR sets or fixes the times of one day, e.g. after a forgotten check-out."""

    check_in: datetime
    check_out: datetime | None = None
    note: str = Field(min_length=2, max_length=200, description="Why the record was changed")

    @model_validator(mode="after")
    def _order(self):
        if self.check_out and self.check_out <= self.check_in:
            raise ValueError("Check-out must be after check-in")
        if self.check_out and (self.check_out - self.check_in).total_seconds() > 24 * 3600:
            raise ValueError("A working day cannot be longer than 24 hours")
        return self


class ArrangementIn(BaseModel):
    arrangement: Arrangement


class ArrangementOut(BaseModel):
    employee_id: int
    arrangement: Arrangement


class AttendanceTotals(BaseModel):
    """One employee's attendance in one month, summed up (Module 3 analytics)."""

    employee_id: int
    year: int
    month: int
    days_present: int
    worked_hours: float
    overtime_hours: float
