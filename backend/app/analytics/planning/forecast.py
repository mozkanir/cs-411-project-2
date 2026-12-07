"""Workforce forecasting models as pure functions (FR-ANL-10…14, AD-18).

Like ``dashboard/kpis.py`` and the payroll calculator, nothing here reads the database. The
models are deliberately simple and explainable, so HR and executives can follow every number:

- *Supply* (who will still be here): a stock-flow model. Each month a share ``q`` of the
  people leaves (the monthly attrition rate measured in the history period), people who have
  already signed join, and known leavers leave:  s(t) = s(t-1) × (1 - q) + hires(t) - exits(t).
  Exits are random events, so the expected value gets a range of ± z × √(cumulative exits)
  (a Poisson approximation; z = 1.28 gives an 80 % range).
- *Attrition of a small department* is pulled toward the company rate (credibility weighting),
  so one exit in a team of three does not mean a third of the team leaves every year.
- *Demand* (who is needed): headcount grows with revenue and shrinks with productivity. The
  average headcount of the history year, centred in its middle, times
  ((1 + revenue growth) / (1 + productivity change)) ^ (months since then / 12) is the level
  required at the horizon end; a headcount target of the plan replaces it for a department.
  The demand moves in a straight line from today's headcount to that level, so a gap is
  closed step by step instead of in the first month.
- *Plan*: hire whatever the supply misses to reach the demand, never let people go:
  p(t) = max(demand(t), p(t-1) × (1 - q) + hires(t) - exits(t)).
- *Costs*: plan headcount × (gross pay per head without bonuses + the bonus per head paid in
  the same calendar month last year) × the planned raises so far.
"""

from collections.abc import Iterable
from datetime import date
from math import erf, sqrt

from app.analytics.dashboard import kpis

Month = kpis.Month


# ---------- Months ----------

def next_months(today: date, count: int) -> list[Month]:
    """The current month and the ``count - 1`` months after it."""
    index = today.year * 12 + today.month - 1
    return [(i // 12, i % 12 + 1) for i in range(index, index + count)]


def interval_share(z: float) -> float:
    """Probability (percent) that a normal value lies within ± z standard deviations."""
    return round(100 * erf(z / sqrt(2)), 0)


# ---------- Attrition ----------

def monthly_rate(exits: float, person_months: float) -> float | None:
    return exits / person_months if person_months else None


def shrunk_rate(exits: float, person_months: float, company_rate: float, prior_person_months: float) -> float:
    """Monthly exit rate of a group, pulled toward the company rate by ``prior_person_months`` of company data."""
    if person_months + prior_person_months <= 0:
        return company_rate
    return (exits + prior_person_months * company_rate) / (person_months + prior_person_months)


def annual_percent(monthly: float | None) -> float | None:
    """A monthly exit probability as the share of people who leave within a year."""
    return None if monthly is None else round(100 * (1 - (1 - monthly) ** 12), 1)


# ---------- Supply and plan ----------

def project(start: float, rate: float, hires: list[int], exits: list[int],
            demand: list[float] | None = None) -> tuple[list[float], list[float], list[float]]:
    """Headcount, expected exits and new hires per month.

    Without ``demand`` this is the supply (nobody new is hired); with it, the plan path that
    hires exactly what is missing to reach the demand.
    """
    headcount, leaving, needed = [], [], []
    current = start
    for t, (joined, known) in enumerate(zip(hires, exits)):
        lost = current * rate + known
        stays = max(current - lost, 0) + joined
        new = max((demand[t] if demand else 0) - stays, 0)
        current = stays + new
        headcount.append(current)
        leaving.append(lost)
        needed.append(new)
    return headcount, leaving, needed


def ranges(expected: list[float], exits: list[float], z: float) -> tuple[list[float], list[float]]:
    """Low and high headcount: ± z × √(cumulative expected exits)."""
    low, high, total = [], [], 0.0
    for value, lost in zip(expected, exits):
        total += lost
        spread = z * sqrt(total)
        low.append(max(value - spread, 0))
        high.append(value + spread)
    return low, high


# ---------- Demand ----------

def growth_ratio(revenue_growth_pct: float, productivity_change_pct: float) -> float:
    """How much the required headcount changes in a year."""
    return (1 + revenue_growth_pct / 100) / (1 + productivity_change_pct / 100)


def required(base: float, ratio: float, months_ahead: int, history_length: int) -> float:
    """Headcount the objectives require ``months_ahead`` months after the current month.

    ``base`` is the average headcount of the last ``history_length`` months. That average
    describes the middle of the history period, (history_length + 1) / 2 months before the
    current month, so the growth runs from there.
    """
    return base * ratio ** ((months_ahead + (history_length + 1) / 2) / 12)


def towards(start: float, target: float, count: int) -> list[float]:
    """A straight line from today's headcount to a target at the last month."""
    return [start + (target - start) * (k + 1) / count for k in range(count)]


# ---------- Revenue ----------

def seasonal_index(revenue: dict[Month, float], months: list[Month]) -> dict[int, float]:
    """Revenue of each calendar month relative to the average month of the history period."""
    known = [revenue[m] for m in months if m in revenue]
    if not known:
        return {}
    average = sum(known) / len(known)
    return {m[1]: revenue[m] / average for m in months if m in revenue and average}


def revenue_forecast(revenue: dict[Month, float], history: list[Month], future: list[Month],
                     growth_pct: float) -> list[float | None]:
    """The average month of the history period, grown at the target rate from the middle of that
    period, times the seasonal index of the calendar month (1 when unknown)."""
    known = [revenue[m] for m in history if m in revenue]
    if not known:
        return [None] * len(future)
    average = sum(known) / len(known)
    season = seasonal_index(revenue, history)
    centre = (len(history) + 1) / 2
    factor = 1 + growth_pct / 100
    return [average * season.get(m[1], 1.0) * factor ** ((k + centre) / 12) for k, m in enumerate(future)]


def change_percent(current: Iterable[float], previous: Iterable[float]) -> float | None:
    """Percent change of the average of ``current`` over the average of ``previous``."""
    current, previous = list(current), list(previous)
    if not current or not previous:
        return None
    before = sum(previous) / len(previous)
    return round(100 * (sum(current) / len(current) / before - 1), 1) if before else None


# ---------- Costs ----------

def raise_factors(future: list[Month], month_of_raise: int, increase_pct: float) -> list[float]:
    """Cumulative pay raise factor for each month: the raise applies from its calendar month on."""
    factors, factor = [], 1.0
    for _year, month in future:
        if month == month_of_raise:
            factor *= 1 + increase_pct / 100
        factors.append(factor)
    return factors


def monthly_cost(headcount: float, base_per_head: float, bonus_per_head: float, factor: float) -> float:
    return headcount * (base_per_head + bonus_per_head) * factor


# ---------- Hiring ----------

def first_need(new_hires: list[float], threshold: float = 0.5) -> int | None:
    """Index of the month by which the hires needed so far add up to ``threshold``
    (e.g. the open seats plus half a person)."""
    total = 0.0
    for i, n in enumerate(new_hires):
        total += n
        if total >= threshold:
            return i
    return None


def pace_gap(needed_per_month: float, past_per_month: float, factor: float) -> bool:
    """True when the hiring pace must rise by more than ``factor`` (and to at least one hire every two months)."""
    return needed_per_month >= 0.5 and needed_per_month > factor * past_per_month
