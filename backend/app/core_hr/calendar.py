"""Date helpers shared by attendance, leave and payroll."""

import calendar
from datetime import date, timedelta


def month_range(year: int, month: int) -> tuple[date, date]:
    """First and last day of a month."""
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def working_days(start: date, end: date) -> int:
    """Monday–Friday days from ``start`` to ``end``, both included."""
    if end < start:
        return 0
    days = 0
    current = start
    while current <= end:
        if current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return days


def overlap(start: date, end: date, other_start: date, other_end: date) -> tuple[date, date] | None:
    """The common part of two date ranges, or None."""
    first, last = max(start, other_start), min(end, other_end)
    return (first, last) if first <= last else None
