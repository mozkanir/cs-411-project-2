"""Features of the attrition model as pure functions (FR-ANL-15, AD-20, AD-21).

A feature describes one person on one day (the first day of a month), using only what was known
before that day, so the model never learns from the future. The features were chosen because
HR can act on them and explain them, and because the research on voluntary turnover keeps finding
them: early tenure, workload, absence, pay against peers, stalled progress, performance and exits
around a person.

Protected attributes are never features (AD-21): age, birth date, gender, nationality and names do
not enter the pipeline at all (``pipeline.anonymize`` drops them), and department is not a feature
either, so the model explains a risk with a reason that can be changed, not with where someone sits.
"""

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from app.analytics.dashboard import kpis

Month = kpis.Month


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    unit: str            # how a value reads: "h a month", "%", …
    step: float          # a meaningful change, in the direction that usually raises the risk
    step_label: str      # that change in words, for the odds ratio
    action: str          # the retention action that addresses it (schemas.ActionType)
    cap: float | None = None


FEATURES: tuple[Feature, ...] = (
    Feature("first_year", "First year in the company", "", 1, "being in the first year", "stay_interview"),
    Feature("tenure_years", "Years in the company", "years", 1, "one more year in the company", "stay_interview",
            cap=10),
    Feature("overtime_hours", "Overtime", "h a month", 10, "10 h more overtime a month", "workload", cap=60),
    Feature("absence_days", "Sick and unexcused days", "days a month", 1, "one more day of absence a month",
            "wellbeing", cap=10),
    Feature("pay_vs_peers", "Pay against position peers", "%", -10, "pay 10 % further below peers",
            "compensation", cap=60),
    Feature("years_since_progress", "Years since the last raise or job change", "years", 1,
            "one more year without a raise or promotion", "career", cap=6),
    Feature("rating", "Latest performance rating", "of 5", -1, "a rating one point lower", "career"),
    Feature("team_exits", "Colleagues who left the department", "% in 6 months", 5,
            "5 % more of the department leaving", "stay_interview", cap=60),
)
KEYS = tuple(f.key for f in FEATURES)
BY_KEY = {f.key: f for f in FEATURES}
TEAM_WINDOW_DAYS = 182


@dataclass
class Subject:
    """A pseudonymous person: employment facts only, no name, birth date or reason text (AD-21)."""

    key: int
    department_id: int
    position_id: int
    hire_date: date
    termination_date: date | None
    voluntary: bool | None  # None while employed; False for exits the company decided
    leaving: bool = False   # has resigned or been given notice: the exit date lies after the run

    def employed_on(self, day: date) -> bool:
        return self.hire_date <= day and (self.termination_date is None or self.termination_date > day)


@dataclass
class Facts:
    """Monthly facts of every subject, already reduced to numbers (filled by the pipeline)."""

    tracked: set[Month] = field(default_factory=set)                   # months with attendance records
    overtime: dict[int, dict[Month, float]] = field(default_factory=dict)
    absence: dict[int, dict[Month, float]] = field(default_factory=dict)  # sick-leave + unexcused days
    pay_ratio: dict[int, dict[Month, float]] = field(default_factory=dict)  # base pay ÷ peer median
    moves: dict[int, list[date]] = field(default_factory=dict)        # raises and job changes
    ratings: dict[int, list[tuple[date, int]]] = field(default_factory=dict)  # (known from, rating), oldest first
    team_exits: dict[tuple[int, date], float] = field(default_factory=dict)  # (department, day) → % of people


def months_before(day: date, count: int) -> list[Month]:
    """The ``count`` complete months before the month of ``day``, oldest first."""
    return kpis.last_months(day, count)


def first_of(month: Month) -> date:
    return date(month[0], month[1], 1)


def _employed_in(subject: Subject, month: Month) -> bool:
    return kpis.employed_days(subject.hire_date, subject.termination_date, month) is not None


def _capped(value: float | None, feature: Feature) -> float | None:
    if value is None or feature.cap is None:
        return value
    return max(-feature.cap, min(feature.cap, value))


def vector(subject: Subject, day: date, facts: Facts, lookback: int) -> list[float | None]:
    """The features of a subject on ``day``, in the order of ``FEATURES``. None means unknown."""
    tenure = (day - subject.hire_date).days / 365.25
    window = [m for m in months_before(day, lookback) if _employed_in(subject, m)]
    tracked = [m for m in window if m in facts.tracked]
    overtime = absence = None
    if tracked:
        overtime = sum(facts.overtime.get(subject.key, {}).get(m, 0.0) for m in tracked) / len(tracked)
        absence = sum(facts.absence.get(subject.key, {}).get(m, 0.0) for m in tracked) / len(tracked)
    pay = None
    ratios = facts.pay_ratio.get(subject.key, {})
    for m in reversed(window):  # the latest approved payslip before the day
        if m in ratios:
            pay = 100 * (ratios[m] - 1)
            break
    moves = facts.moves.get(subject.key, [])
    last_move = moves[bisect_left(moves, day) - 1] if bisect_left(moves, day) else subject.hire_date
    rating = None
    for known_from, value in reversed(facts.ratings.get(subject.key, [])):
        if known_from < day:
            rating = float(value)
            break
    values = {
        "first_year": 1.0 if tenure < 1 else 0.0,
        "tenure_years": tenure,
        "overtime_hours": overtime,
        "absence_days": absence,
        "pay_vs_peers": pay,
        "years_since_progress": (day - max(last_move, subject.hire_date)).days / 365.25,
        "rating": rating,
        "team_exits": facts.team_exits.get((subject.department_id, day)),
    }
    return [_capped(values[f.key], f) for f in FEATURES]


# ---------- Helpers that turn raw facts into the monthly numbers above ----------

def peer_ratios(payslips: Iterable[tuple[int, Month, float]], position_of: dict[int, int],
                department_of: dict[int, int], min_peers: int = 3) -> dict[int, dict[Month, float]]:
    """Base pay of each person ÷ the median of the same position in the same payroll month; a position
    with fewer than ``min_peers`` paid people is compared with its whole department instead."""
    by_position: dict[tuple[int, Month], list[float]] = defaultdict(list)
    by_department: dict[tuple[int, Month], list[float]] = defaultdict(list)
    rows = [(key, month, pay) for key, month, pay in payslips if pay > 0 and key in position_of]
    for key, month, pay in rows:
        by_position[(position_of[key], month)].append(pay)
        by_department[(department_of[key], month)].append(pay)
    ratios: dict[int, dict[Month, float]] = defaultdict(dict)
    for key, month, pay in rows:
        peers = by_position[(position_of[key], month)]
        if len(peers) < min_peers:
            peers = by_department[(department_of[key], month)]
        if len(peers) >= min_peers:
            ratios[key][month] = pay / median(peers)
    return dict(ratios)


def team_exit_shares(subjects: list[Subject], days: Iterable[date]) -> dict[tuple[int, date], float]:
    """Voluntary exits of each department in the 6 months before each day, in % of its people on that day."""
    by_department: dict[int, list[Subject]] = defaultdict(list)
    for s in subjects:
        by_department[s.department_id].append(s)
    shares = {}
    for department, people in by_department.items():
        timeline = kpis.Timeline(people)
        exits = sorted(s.termination_date for s in people if s.voluntary)
        for day in days:
            headcount = timeline.headcount(day - timedelta(days=1))
            left = bisect_left(exits, day) - bisect_left(exits, day - timedelta(days=TEAM_WINDOW_DAYS))
            shares[(department, day)] = 100 * left / headcount if headcount else 0.0
    return shares


# ---------- Explaining a value ----------

def describe(key: str, value: float | None, average: float | None, show_pay: bool = True) -> str:
    """One line for a person's factor, e.g. "24 h overtime a month (average 6 h)"."""
    if value is None:
        return "not known yet"
    if key == "first_year":
        return "joined less than a year ago" if value else "more than a year in the company"
    if key == "pay_vs_peers":
        if not show_pay:
            return "pay compared with peers in the same position"
        side = "below" if value < 0 else "above"
        return f"{abs(value):.0f} % {side} the median of the same position" if abs(value) >= 1 else "in line with peers"
    if key == "rating":
        return f"rated {value:.0f} of 5" + (f" (average {average:.1f})" if average is not None else "")
    feature = BY_KEY[key]
    digits = 0 if abs(value) >= 10 else 1
    text = f"{value:.{digits}f} {feature.unit}"
    if key == "overtime_hours":
        text = f"{value:.0f} h overtime a month"
    if average is not None:
        text += f" (average {average:.{1 if abs(average) < 10 else 0}f})"
    return text
