"""Asks Module 1 whether a leave request is possible, before the user confirms it.

The rules belong to ``core_hr.leave``, which checks them again in ``submit``. They are asked here through its
public functions, because ``submit`` cannot be tried without creating the request.
"""

from datetime import date

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core_hr.calendar import working_days
from app.core_hr.leave import service as leave
from app.core_hr.leave.schemas import LeaveRequestCreate
from app.pagination import PageParams


def problem(db: Session, user, employee, leave_type_id: int, start: date, end: date) -> str | None:
    """Why the user cannot request this leave, or None. ``employee`` is the user's own record."""
    try:
        LeaveRequestCreate(leave_type_id=leave_type_id, start_date=start, end_date=end)
    except ValidationError as error:
        return error.errors()[0]["msg"].removeprefix("Value error, ")
    if not employee.is_active:
        return "Former employees cannot request leave"
    if start < employee.hire_date:
        return "Leave cannot start before your hire date"
    days = working_days(start, end)
    if not days:
        return "The selected dates fall on a weekend"
    for status in ("pending", "approved"):
        items, _ = leave.search(db, user, PageParams(1, 100), status=status, mine=True)
        if any(r.start_date <= end and r.end_date >= start for r in items):
            return "You already have a request for some of these days"
    balance = next((b for b in leave.balances(db, user, employee.id, start.year)
                    if b.leave_type_id == leave_type_id), None)
    if balance is None:
        return "This leave type is no longer offered"
    if balance.available is not None and days > balance.available:
        return (f"Not enough {balance.name.lower()} balance: you asked for {days} day{'' if days == 1 else 's'} but "
                f"{balance.available} are available")
    return None
