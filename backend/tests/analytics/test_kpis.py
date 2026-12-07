"""The indicator formulas of the HR dashboard as pure functions (FR-ANL-02…04, FR-ANL-08)."""

from dataclasses import dataclass
from datetime import date

from app.analytics.dashboard import kpis


@dataclass
class P:
    hire_date: date
    termination_date: date | None = None


@dataclass
class L:
    leave_type_code: str
    start_date: date
    end_date: date


def test_fr_anl_01_trend_months_are_the_last_complete_months():
    assert kpis.last_months(date(2026, 12, 6), 3) == [(2026, 9), (2026, 10), (2026, 11)]
    assert kpis.last_months(date(2026, 2, 28), 3) == [(2025, 11), (2025, 12), (2026, 1)]
    assert kpis.label((2026, 3)) == "2026-03" and kpis.previous((2026, 1)) == (2025, 12)


def test_fr_anl_02_headcount_counts_people_employed_at_the_end_of_the_day():
    timeline = kpis.Timeline([P(date(2025, 1, 1)), P(date(2025, 1, 1), date(2025, 6, 15)), P(date(2025, 3, 1))])
    assert timeline.headcount(date(2024, 12, 31)) == 0
    assert timeline.headcount(date(2025, 2, 1)) == 2
    assert timeline.headcount(date(2025, 6, 14)) == 3
    assert timeline.headcount(date(2025, 6, 15)) == 2  # the leaver's last day is over
    assert timeline.hired(date(2025, 3, 1), date(2025, 3, 31)) == 1
    assert timeline.left(date(2025, 6, 1), date(2025, 6, 30)) == 1


def test_fr_anl_03_turnover_is_exits_over_average_headcount():
    timeline = kpis.Timeline([P(date(2025, 1, 1)), P(date(2025, 1, 1), date(2025, 6, 15)), P(date(2025, 3, 1))])
    # June: 3 people at the start, 2 at the end, one exit: 1 / 2.5
    assert timeline.average((2025, 6)) == 2.5
    assert timeline.turnover([(2025, 6)]) == 40.0
    assert timeline.turnover([(2025, 7)]) == 0.0
    assert kpis.Timeline([]).turnover([(2025, 6)]) is None  # nobody to divide by
    months = kpis.last_months(date(2026, 1, 15), 14)
    assert kpis.rolling(months, 13) == months[2:14] and kpis.rolling(months, 10) is None


def test_fr_anl_04_absence_of_one_person_in_one_month():
    workdays = kpis.Workdays(date(2026, 6, 1), date(2026, 6, 30))  # June 2026: 22 working days
    span = kpis.employed_days(date(2020, 1, 1), None, (2026, 6))
    leave = [L("SICK", date(2026, 6, 4), date(2026, 6, 5)),      # Thursday-Friday: 2 days
             L("ANNUAL", date(2026, 6, 12), date(2026, 6, 15))]  # Friday-Monday: 2 working days
    result = kpis.absence(workdays, span, leave, {"SICK"}, days_present=17, has_attendance=True)
    assert result == {"expected": 20, "absence_leave": 2, "planned_leave": 2, "unexcused": 1}
    # Without attendance records in the month, missing check-ins are not counted as absence.
    assert kpis.absence(workdays, span, leave, {"SICK"}, 0, has_attendance=False)["unexcused"] == 0
    # Somebody hired on 15 June is expected only from then on.
    assert kpis.employed_days(date(2026, 6, 15), None, (2026, 6)) == (date(2026, 6, 15), date(2026, 6, 30))
    assert kpis.employed_days(date(2026, 7, 1), None, (2026, 6)) is None


def test_fr_anl_08_status_against_target_and_bands():
    assert kpis.status(10, 12) == "ok"
    assert kpis.status(13, 12) == "warning"
    assert kpis.status(15.1, 12) == "critical"  # more than 25 % above the target
    assert kpis.status(None, 12) is None
    assert kpis.top({"a": 5, "b": 4, "c": 3}, limit=2) == [("a", 5), ("b", 4), ("Other", 3)]
    assert kpis.band(0.5, kpis.TENURE_BANDS) == "Under 1 year" and kpis.band(7, kpis.TENURE_BANDS) == "5+ years"
    assert kpis.rate(1, 3) == 33.3 and kpis.rate(1, 0) is None
