"""Workforce indicators as pure functions (FR-ANL-02…07).

Like the payroll calculator, nothing here reads the database: the service gathers the
data through the other modules' services, and these functions turn it into numbers.
That keeps every formula easy to test and to explain (Testability).

Definitions:
- *Headcount* on a day counts the people employed at the end of that day; somebody whose
  termination date is that day has already left.
- *Turnover rate* = exits / average headcount × 100. Over 12 months this is the yearly rate;
  the dashboard shows it as a rolling 12-month value for every month.
- *Absenteeism rate* = (days of absence leave + unexcused absent days) / expected working days
  × 100. Expected days are the working days of the employment period minus planned leave;
  an unexcused day is an expected day without a check-in and without absence leave.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta

from app.core_hr.calendar import month_range

Month = tuple[int, int]  # (year, month)

TENURE_BANDS = [("Under 1 year", 1), ("1–3 years", 3), ("3–5 years", 5), ("5+ years", None)]
AGE_BANDS = [("Under 25", 25), ("25–34", 35), ("35–44", 45), ("45–54", 55), ("55+", None)]


# ---------- Months ----------

def last_months(today: date, count: int) -> list[Month]:
    """The last ``count`` complete months before ``today``, oldest first."""
    index = today.year * 12 + today.month - 1  # the current month, which is not complete
    return [((i - 1) // 12, (i - 1) % 12 + 1) for i in range(index - count + 1, index + 1)]


def bounds(month: Month) -> tuple[date, date]:
    return month_range(*month)


def label(month: Month) -> str:
    return f"{month[0]}-{month[1]:02d}"


def previous(month: Month) -> Month:
    return (month[0] - 1, 12) if month[1] == 1 else (month[0], month[1] - 1)


# ---------- Organization ----------

def subtree(departments, root_id: int) -> set[int]:
    """A department and all its sub-departments (``departments`` have ``id`` and ``parent_id``)."""
    children = defaultdict(list)
    for d in departments:
        children[d.parent_id].append(d.id)
    found, stack = set(), [root_id]
    while stack:
        current = stack.pop()
        found.add(current)
        stack.extend(children[current])
    return found


# ---------- Small helpers ----------

def rate(part: float, whole: float, digits: int = 1) -> float | None:
    """``part / whole`` in percent, or None when there is nothing to divide by."""
    return round(100 * part / whole, digits) if whole else None


def mean(values: Iterable[float | None], digits: int = 1) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), digits) if values else None


def status(value: float | None, target: float | None) -> str | None:
    """Above the target is a warning, more than 25 % above it is critical (lower is better)."""
    if value is None or target is None:
        return None
    if value <= target:
        return "ok"
    return "critical" if value > target * 1.25 else "warning"


def years_between(start: date, end: date) -> float:
    return (end - start).days / 365.25


def band(value: float, bands) -> str:
    for name, upper in bands:
        if upper is None or value < upper:
            return name
    return bands[-1][0]


def count_bands(values: Iterable[float], bands) -> list[tuple[str, int]]:
    counts = {name: 0 for name, _ in bands}
    for value in values:
        counts[band(value, bands)] += 1
    return list(counts.items())


def top(counts: dict[str, int], limit: int = 5) -> list[tuple[str, int]]:
    """The ``limit`` largest groups, the rest folded into "Other"."""
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    head, tail = ranked[:limit], ranked[limit:]
    if tail:
        head.append(("Other", sum(n for _, n in tail)))
    return head


# ---------- Headcount timeline ----------

class Timeline:
    """Hire and termination dates of a group, sorted, so headcount on any day is two binary searches."""

    def __init__(self, people: Iterable) -> None:
        people = list(people)
        self.hires = sorted(p.hire_date for p in people)
        self.exits = sorted(p.termination_date for p in people if p.termination_date)

    def headcount(self, day: date) -> int:
        return bisect_right(self.hires, day) - bisect_right(self.exits, day)

    def hired(self, first: date, last: date) -> int:
        return bisect_right(self.hires, last) - bisect_left(self.hires, first)

    def left(self, first: date, last: date) -> int:
        return bisect_right(self.exits, last) - bisect_left(self.exits, first)

    def average(self, month: Month) -> float:
        first, last = bounds(month)
        return (self.headcount(first - timedelta(days=1)) + self.headcount(last)) / 2

    def turnover(self, months: list[Month]) -> float | None:
        """Exits in the months / their average headcount, in percent."""
        if not months:
            return None
        exits = sum(self.left(*bounds(m)) for m in months)
        average = sum(self.average(m) for m in months) / len(months)
        return rate(exits, average)


def rolling(months: list[Month], index: int, length: int = 12) -> list[Month] | None:
    """The ``length`` months ending at ``months[index]``, or None when the list does not reach back that far."""
    return months[index - length + 1:index + 1] if index >= length - 1 else None


# ---------- Working days ----------

class Workdays:
    """Monday–Friday days of a period, sorted, so counting the days between two dates is fast."""

    def __init__(self, start: date, end: date) -> None:
        self.days = [start + timedelta(days=i) for i in range((end - start).days + 1)
                     if (start + timedelta(days=i)).weekday() < 5]

    def between(self, first: date, last: date) -> int:
        if last < first:
            return 0
        return bisect_right(self.days, last) - bisect_left(self.days, first)


def employed_days(hire: date, termination: date | None, month: Month) -> tuple[date, date] | None:
    """The part of a month in which a person was employed (the termination day is a working day)."""
    first, last = bounds(month)
    start, end = max(first, hire), min(last, termination or last)
    return (start, end) if start <= end else None


# ---------- Absence of one person in one month ----------

def absence(workdays: Workdays, employed: tuple[date, date], leave: list, absence_codes: set[str],
            days_present: int, has_attendance: bool) -> dict[str, float]:
    """Expected days, absence-leave days, planned-leave days and unexcused days of one person in one month.

    ``leave`` holds the person's approved leave (objects with ``leave_type_code``, ``start_date``,
    ``end_date``). Unexcused days are only counted when the month has attendance records at all,
    otherwise a month before attendance tracking started would look like 100 % absence.
    """
    first, last = employed
    scheduled = workdays.between(first, last)
    planned = absent = 0
    for item in leave:
        days = workdays.between(max(first, item.start_date), min(last, item.end_date))
        if item.leave_type_code in absence_codes:
            absent += days
        else:
            planned += days
    expected = max(scheduled - planned, 0)
    absent = min(absent, expected)
    unexcused = max(expected - absent - days_present, 0) if has_attendance else 0
    return {"expected": expected, "absence_leave": absent, "planned_leave": planned, "unexcused": unexcused}
