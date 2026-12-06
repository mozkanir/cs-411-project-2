"""Attendance and work arrangements (FR-CORE-07, FR-CORE-09).

Employees check in and out once a day. Worked hours are the time between the two;
anything above the standard working day from ``config.yaml`` is overtime. Payroll
reads the monthly overtime through ``overtime_hours``.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.attendance import repository as repo
from app.core_hr.attendance.models import Arrangement, AttendanceRecord, WorkArrangement
from app.core_hr.attendance.schemas import AttendanceDay, AttendanceMonth, AttendanceTotals, TodayStatus
from app.core_hr.calendar import month_range
from app.core_hr.employees import service as employees
from app.database import utcnow
from app.errors import Conflict, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit


def _hours(record: AttendanceRecord, standard: float) -> tuple[float | None, float]:
    if record.check_out is None:
        return None, 0.0
    worked = round((record.check_out - record.check_in).total_seconds() / 3600, 2)
    return worked, round(max(worked - standard, 0.0), 2)


def _day(record: AttendanceRecord, standard: float) -> AttendanceDay:
    worked, overtime = _hours(record, standard)
    return AttendanceDay(id=record.id, work_date=record.work_date, check_in=record.check_in,
                         check_out=record.check_out, worked_hours=worked, overtime_hours=overtime,
                         note=record.note, corrected=record.corrected_by_id is not None)


def _own_active(db: Session, user):
    employee = employees.get_own(db, user)
    if not employee.is_active:
        raise PermissionDenied("Former employees cannot record attendance")
    return employee


# ---------- Check-in / check-out ----------

def today(db: Session, settings: Settings, user) -> TodayStatus:
    employee = employees.get_own(db, user)
    work_date = date.today()
    record = repo.get_day(db, employee.id, work_date)
    standard = settings.working_time.standard_hours_per_day
    return TodayStatus(
        work_date=work_date, checked_in=record is not None,
        checked_out=record is not None and record.check_out is not None,
        day=_day(record, standard) if record else None, arrangement=arrangement_of(db, employee.id),
    )


def check_in(db: Session, settings: Settings, user) -> TodayStatus:
    employee = _own_active(db, user)
    if repo.get_day(db, employee.id, date.today()):
        raise Conflict("You have already checked in today")
    repo.add(db, AttendanceRecord(employee_id=employee.id, work_date=date.today(), check_in=utcnow()))
    db.commit()
    return today(db, settings, user)


def check_out(db: Session, settings: Settings, user) -> TodayStatus:
    employee = _own_active(db, user)
    record = repo.get_day(db, employee.id, date.today())
    if record is None:
        raise Conflict("You have not checked in today")
    if record.check_out is not None:
        raise Conflict("You have already checked out today")
    record.check_out = utcnow()
    db.commit()
    return today(db, settings, user)


# ---------- Reports ----------

def month_report(db: Session, settings: Settings, user, employee_id: int, year: int, month: int) -> AttendanceMonth:
    """Daily records with worked hours and overtime. HR, payroll, the employee and their manager can see it."""
    employee = employees.get_for(db, user, employee_id)
    standard = settings.working_time.standard_hours_per_day
    start, end = month_range(year, month)
    days = [_day(r, standard) for r in repo.between(db, employee.id, start, end)]
    return AttendanceMonth(
        employee_id=employee.id, full_name=employee.full_name, year=year, month=month,
        standard_hours_per_day=standard, days_present=len(days),
        worked_hours=round(sum(d.worked_hours or 0 for d in days), 2),
        overtime_hours=round(sum(d.overtime_hours for d in days), 2),
        days=days,
    )


def overtime_hours(db: Session, settings: Settings, employee_id: int, year: int, month: int) -> float:
    """Total overtime of an employee in a month; used by payroll."""
    standard = settings.working_time.standard_hours_per_day
    start, end = month_range(year, month)
    return round(sum(_hours(r, standard)[1] for r in repo.between(db, employee_id, start, end)), 2)


def overtime_by_employee(db: Session, settings: Settings, year: int, month: int) -> dict[int, float]:
    """Overtime hours of every employee in a month, in one query; used by the payroll run."""
    standard = settings.working_time.standard_hours_per_day
    start, end = month_range(year, month)
    totals: dict[int, float] = {}
    for record in repo.all_between(db, start, end):
        totals[record.employee_id] = totals.get(record.employee_id, 0.0) + _hours(record, standard)[1]
    return {employee_id: round(hours, 2) for employee_id, hours in totals.items()}


def monthly_totals(db: Session, settings: Settings, start: date, end: date) -> list[AttendanceTotals]:
    """Days present, worked and overtime hours per employee and month between ``start`` and ``end``.

    Summed in the database with one query per month, so 5,000 employees stay fast (Module 3).
    """
    standard = settings.working_time.standard_hours_per_day
    totals = []
    year, month = start.year, start.month
    while date(year, month, 1) <= end:
        first, last = month_range(year, month)
        for employee_id, days, worked, overtime in repo.totals_between(db, max(first, start), min(last, end), standard):
            totals.append(AttendanceTotals(employee_id=employee_id, year=year, month=month, days_present=days,
                                           worked_hours=round(worked or 0, 2), overtime_hours=round(overtime or 0, 2)))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return totals


def correct(db: Session, settings: Settings, actor, employee_id: int, work_date: date,
            check_in, check_out, note: str) -> AttendanceDay:
    """HR creates or fixes one day's record. The change is audited."""
    employee = employees.get(db, employee_id)
    if work_date > date.today():
        raise ValidationFailed("Attendance cannot be recorded for a future day")
    if work_date < employee.hire_date:
        raise ValidationFailed("The day is before the hire date")
    record = repo.get_day(db, employee.id, work_date)
    if record is None:
        record = repo.add(db, AttendanceRecord(employee_id=employee.id, work_date=work_date, check_in=check_in))
    record.check_in, record.check_out, record.note, record.corrected_by_id = check_in, check_out, note, actor.id
    audit.record(db, "attendance.corrected", actor, "employee", employee.id, f"{work_date}: {note}")
    db.commit()
    return _day(record, settings.working_time.standard_hours_per_day)


# ---------- Work arrangement ----------

def arrangement_of(db: Session, employee_id: int) -> Arrangement:
    row = repo.get_arrangement(db, employee_id)
    return Arrangement(row.arrangement) if row else Arrangement.ON_SITE


def get_arrangement(db: Session, user, employee_id: int) -> Arrangement:
    employees.get_for(db, user, employee_id)
    return arrangement_of(db, employee_id)


def set_arrangement(db: Session, actor, employee_id: int, arrangement: Arrangement) -> Arrangement:
    employee = employees.get(db, employee_id)
    row = repo.get_arrangement(db, employee.id)
    previous = Arrangement(row.arrangement) if row else Arrangement.ON_SITE
    if previous != arrangement:
        if row is None:
            repo.add(db, WorkArrangement(employee_id=employee.id, arrangement=arrangement))
        else:
            row.arrangement = arrangement
        audit.record(db, "employee.arrangement_changed", actor, "employee", employee.id,
                     f"{previous} -> {arrangement}")
        db.commit()
    return arrangement


def days_on(db: Session, settings: Settings, employee_ids: list[int], work_date: date) -> dict[int, AttendanceDay]:
    """The attendance of several people on one day, for the team page (FR-CORE-15)."""
    standard = settings.working_time.standard_hours_per_day
    return {r.employee_id: _day(r, standard) for r in repo.on_day(db, employee_ids, work_date)}


def arrangements_by_employee(db: Session, employee_ids: list[int]) -> dict[int, Arrangement]:
    found = {a.employee_id: a.arrangement for a in repo.arrangements_of(db, employee_ids)}
    return {i: found.get(i, Arrangement.ON_SITE) for i in employee_ids}
