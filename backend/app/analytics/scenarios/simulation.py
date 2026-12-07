"""Scenario simulation as pure functions (feature 3.2.5, FR-ANL-28…30, AD-24).

Like the dashboard formulas (``kpis.py``), the forecast models (``planning/forecast.py``) and the skill
rules (``skills/matching.py``), nothing here reads the database. The service measures the history once
(``planning.service.measure``), turns every department into a :class:`Unit` and every change of a scenario
into a :class:`Lever`; :func:`run` projects the baseline and the scenario with the *same* stock-flow model as
the workforce forecast, so with no changes the scenario is exactly the forecast "with the plan":

    each month   exits = headcount × monthly attrition + known leavers
                 stays = headcount − exits − layoffs − people moved out + signed hires + people moved in
                 hires = max(demand − stays, 0)   (none during a hiring freeze)
                 headcount = stays + hires

Business impact over the horizon (every number is one rule):
- *Labor cost*: headcount × pay per head (× raises), the bonus per head of the calendar month, the extra pay
  of new or moved people and of pay adjustments, and the overtime pay that changes with the capacity.
- *Overtime*: the recent overtime hours of a department change by ``absorption`` × the difference in
  headcount × a full-time month, never below zero: fewer people means more overtime for the rest.
- *One-off costs*: hiring (``hiring_cost_months`` of pay per hire), severance (``severance_months`` per
  layoff), bonuses, trainings and retention programmes.
- *Revenue at risk*: person-months of work nobody does (headcount below the demand, and a seat that stays
  empty for the recruiting lead time after each replaced exit) × revenue per employee × ``unfilled_share``.
- *Net impact* = (baseline cost + baseline revenue at risk) − (scenario cost + scenario revenue at risk):
  positive means the scenario is better for the business than the plan.
- *Behavioural effects*: the attrition model (3.2.3) rates every scored person with changed feature values
  (overtime, pay against peers, years since the last raise); a department's exit rate is multiplied by
  the share of voluntary exits × (new risk ÷ old risk) — see :func:`group_factor` and :func:`rate_factor`.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.analytics.dashboard import kpis
from app.analytics.planning import forecast as fc

Month = kpis.Month
ONE_OFFS = ("hiring", "severance", "bonus", "training", "programme")


# ---------- Months ----------

def month_index(future: list[Month], label: str) -> int:
    """Position of a "YYYY-MM" month in the horizon: negative before it, ≥ len(future) after it."""
    year, month = (int(x) for x in label.split("-"))
    first = future[0]
    return (year * 12 + month) - (first[0] * 12 + first[1])


# ---------- Inputs ----------

@dataclass
class Unit:
    """One department's own people, as the forecast measured them."""

    id: int
    current: int
    rate: float                      # monthly exit probability (all exits)
    joining: list[int]               # signed hires per month
    leaving: list[int]               # known leavers per month
    average: float                   # average headcount of the history period
    target: int | None               # headcount target of the plan
    base_cost: float                 # monthly pay per head without bonuses
    bonus: dict[int, float]          # bonus per head by calendar month
    overtime: float = 0.0            # overtime hours a month (recent months), whole department
    planned_seats: int = 0


@dataclass
class World:
    """What is shared by all departments: the horizon, the objectives and the business rules."""

    future: list[Month]
    history_length: int
    revenue_growth_pct: float
    productivity_change_pct: float
    salary_increase_pct: float
    salary_increase_month: int
    revenue: list[float | None]      # revenue forecast per month (company)
    revenue_per_employee: float | None  # a month
    fte_hours: float | None          # hours of a full-time month
    voluntary_share: float           # share of exits that people choose
    lead_months: float               # recruiting lead time
    overtime_multiplier: float = 1.5
    hiring_cost_months: float = 3.0
    severance_months: float = 3.0
    absorption: float = 0.5
    unfilled_share: float = 0.5
    attrition_factor: float = 1.0    # sensitivity: all exit rates × this


@dataclass
class Lever:
    """One change of a scenario, resolved to departments and months by the service.

    ``units`` are the departments it applies to (own people); ``t0`` is the month index it starts in and
    ``t1`` the index it ends before (freeze, retention programme). Kinds as in ``models.ChangeKind``.
    """

    kind: str
    units: list[int]
    t0: int
    t1: int | None = None
    people: float | None = None
    percent: float | None = None
    amount: float | None = None
    target: int | None = None        # transfers: the receiving department
    mode: str | None = None          # reductions: "attrition" or "layoff"
    lift: dict[int, float] = field(default_factory=dict)  # pay adjustment: monthly extra pay per department

    def active(self, t: int) -> bool:
        return t >= self.t0 and (self.t1 is None or t < self.t1)


# ---------- Results ----------

@dataclass
class Path:
    """Monthly figures of one department (or of the company, when added up)."""

    headcount: list[float]
    demand: list[float]              # capacity planned: the work plus extra hires
    work: list[float]                # headcount the work needs
    exits: list[float]
    layoffs: list[float]
    hires: list[float]
    pay: list[float]                 # labor cost without overtime changes
    overtime: list[float]            # overtime hours a month
    overtime_pay: list[float]        # change of overtime pay against the measured overtime
    shortfall: list[float]           # person-months of unfilled work (work − headcount, vacancies)
    vacancy: list[float]             # … of which seats stay empty for the lead time after a replaced exit
    one_off: dict[str, list[float]]

    @staticmethod
    def empty(h: int) -> "Path":
        return Path(*([0.0] * h for _ in range(11)), one_off={k: [0.0] * h for k in ONE_OFFS})

    def add(self, other: "Path") -> None:
        for name in ("headcount", "demand", "work", "exits", "layoffs", "hires", "pay", "overtime", "overtime_pay", "shortfall",
                     "vacancy"):
            mine, theirs = getattr(self, name), getattr(other, name)
            for t in range(len(mine)):
                mine[t] += theirs[t]
        for k in ONE_OFFS:
            for t in range(len(self.one_off[k])):
                self.one_off[k][t] += other.one_off[k][t]

    def cost(self) -> list[float]:
        """Labor cost per month: pay and overtime pay (recurring)."""
        return [p + o for p, o in zip(self.pay, self.overtime_pay)]

    def one_off_total(self) -> float:
        return sum(sum(v) for v in self.one_off.values())


@dataclass
class Outcome:
    units: dict[int, Path]
    total: Path
    revenue_at_risk: list[float]

    def total_cost(self) -> float:
        return sum(self.total.cost()) + self.total.one_off_total()

    def net_against(self, baseline: "Outcome") -> float:
        """Positive: cheaper (cost and revenue at risk together) than ``baseline``."""
        return (baseline.total_cost() + sum(baseline.revenue_at_risk)) - (self.total_cost() + sum(self.revenue_at_risk))


# ---------- The projection ----------

def demand_paths(units: Iterable[Unit], world: World) -> dict[int, list[float]]:
    """The headcount each department needs every month (the rules of ``forecast.required`` and ``towards``)."""
    h = len(world.future)
    ratio = fc.growth_ratio(world.revenue_growth_pct, world.productivity_change_pct)
    out = {}
    for u in units:
        level = u.target if u.target is not None else fc.required(u.average, ratio, h - 1, world.history_length)
        out[u.id] = fc.towards(u.current, level, h)
    return out


def run(units: list[Unit], world: World, levers: list[Lever], effects: dict[int, tuple[int, float]] | None = None,
        baseline: "Outcome | None" = None) -> Outcome:
    """Project every department with the levers applied.

    Two quantities drive a department: the *work* (the headcount the objectives require, less work a
    reduction removes, plus work that moves in with people) and the *capacity* it plans for (the work
    plus extra hires). Hiring fills the capacity; unfilled work puts revenue at risk; capacity above the
    work relieves overtime. ``effects`` are behavioural effects {department: (first month, factor on the
    exit rate)} from the attrition model; ``baseline`` is the projection without changes, against which
    overtime changes.
    """
    h = len(world.future)
    effects = effects or {}
    by_id = {u.id: u for u in units}
    demand = demand_paths(units, world)
    raises = fc.raise_factors(world.future, world.salary_increase_month, world.salary_increase_pct)

    work = {u.id: list(demand[u.id]) for u in units}  # headcount the work needs
    extra_need = {u.id: [0.0] * h for u in units}      # capacity planned beyond the work (hires)
    layoffs = {u.id: [0.0] * h for u in units}
    frozen = {u.id: [False] * h for u in units}
    rate_f = {u.id: [world.attrition_factor] * h for u in units}
    pay_f = {u.id: [1.0] * h for u in units}
    extra = {u.id: [0.0] * h for u in units}       # fixed extra pay a month (before raises)
    lift = {u.id: [0.0] * h for u in units}        # pay adjustment a month, scales with headcount
    bonus = {u.id: [0.0] * h for u in units}       # one-off bonus per head (amount) in a month
    bonus_pct = {u.id: [0.0] * h for u in units}   # one-off bonus in percent of pay per head
    global_cost = {k: [0.0] * h for k in ONE_OFFS}
    moves = []
    for lever in levers:
        if lever.t0 >= h:
            continue
        t0 = max(lever.t0, 0)
        span = [t for t in range(t0, h) if lever.active(t)]
        if lever.kind == "hire":
            for u in lever.units:
                for t in span:
                    extra_need[u][t] += lever.people or 0
                    if lever.amount:
                        extra[u][t] += (lever.people or 0) * (lever.amount - by_id[u].base_cost)
        elif lever.kind == "reduce":
            for u in lever.units:
                for t in span:
                    work[u][t] -= lever.people or 0
                if lever.mode == "layoff":
                    layoffs[u][t0] += lever.people or 0
        elif lever.kind == "freeze":
            for u in lever.units:
                for t in span:
                    frozen[u][t] = True
        elif lever.kind == "transfer":
            moves.append((t0, lever.units[0], lever.target, lever.people))
        elif lever.kind == "raise":
            for u in lever.units:
                for t in span:
                    pay_f[u][t] *= 1 + (lever.percent or 0) / 100
        elif lever.kind == "pay_equity":
            for u, monthly in lever.lift.items():
                if u in lift:
                    for t in span:
                        lift[u][t] += monthly
        elif lever.kind == "bonus":
            for u in lever.units:
                if lever.amount:
                    bonus[u][t0] += lever.amount
                elif lever.percent:
                    bonus_pct[u][t0] += lever.percent
        elif lever.kind == "retention":
            for u in lever.units:
                for t in span:
                    rate_f[u][t] *= 1 + (lever.percent or 0) / 100
            for t in span:
                global_cost["programme"][t] += lever.amount or 0
        elif lever.kind == "training":
            global_cost["training"][t0] += (lever.people or 0) * (lever.amount or 0)
    for u, (start, factor) in effects.items():
        if u in rate_f:
            for t in range(max(start, 0), h):
                rate_f[u][t] *= factor

    paths = {u.id: Path.empty(h) for u in units}
    state = {u.id: float(u.current) for u in units}
    moved_in_pay = {u.id: [0.0] * h for u in units}
    for t in range(h):
        moved_in = {u.id: 0.0 for u in units}
        for t0, source, target, people in moves:
            if t0 != t or source not in state or target not in state:
                continue
            before = state[source]
            n = min(people if people is not None else before, before)
            if n <= 0:
                continue
            state[source] -= n
            moved_in[target] += n
            share = 1.0 if people is None else n / before
            for k in range(t, h):  # the people take their share of the work and of the planned capacity
                for plan in (work, extra_need):
                    moving = share * plan[source][k]
                    plan[source][k] -= moving
                    plan[target][k] += moving
                moved_in_pay[target][k] += n * (by_id[source].base_cost - by_id[target].base_cost)
        for u in units:
            p = paths[u.id]
            current = state[u.id]
            lost = current * min(u.rate * rate_f[u.id][t], 1.0) + u.leaving[t]
            cut = min(layoffs[u.id][t], max(current - lost, 0))
            stays = max(current - lost - cut, 0) + u.joining[t] + moved_in[u.id]
            needed_work = max(work[u.id][t], 0.0)
            capacity = max(needed_work + extra_need[u.id][t], 0.0)
            new = 0.0 if frozen[u.id][t] else max(capacity - stays, 0)
            current = stays + new
            state[u.id] = current
            per_head = u.base_cost * pay_f[u.id][t] * raises[t]
            month = world.future[t][1]
            p.headcount[t], p.demand[t], p.work[t] = current, capacity, needed_work
            p.exits[t], p.layoffs[t], p.hires[t] = lost, cut, new
            scale = current / u.current if u.current else 1.0
            p.pay[t] = (current * (per_head + u.bonus.get(month, 0.0) * raises[t])
                        + (extra[u.id][t] + moved_in_pay[u.id][t] + lift[u.id][t] * scale) * raises[t])
            p.overtime[t] = u.overtime
            if baseline is not None and world.fte_hours:
                b = baseline.units[u.id]
                # Overtime follows the work (less work, less overtime) and the gap between people and work.
                reference = u.overtime * (needed_work / b.work[t]) if b.work[t] > 0 else 0.0
                gap = (current - needed_work) - (b.headcount[t] - b.work[t])
                p.overtime[t] = max(reference - world.absorption * gap * world.fte_hours, 0.0)
                hourly = u.base_cost * raises[t] / world.fte_hours
                p.overtime_pay[t] = (p.overtime[t] - u.overtime) * hourly * world.overtime_multiplier
            vacancy = min(new, lost) * world.lead_months
            p.shortfall[t] = max(needed_work - current, 0) + vacancy
            p.vacancy[t] = vacancy
            p.one_off["hiring"][t] = new * world.hiring_cost_months * per_head
            p.one_off["severance"][t] = cut * world.severance_months * per_head
            p.one_off["bonus"][t] = current * (bonus[u.id][t] + bonus_pct[u.id][t] / 100 * per_head)
    total = Path.empty(h)
    for p in paths.values():
        total.add(p)
    for k, values in global_cost.items():
        for t in range(h):
            total.one_off[k][t] += values[t]
    worth = (world.revenue_per_employee or 0) * world.unfilled_share
    return Outcome(paths, total, [s * worth for s in total.shortfall])


# ---------- Behavioural effects (attrition model) ----------

def group_factor(risk: Callable[[list], float], rows: Iterable[tuple[int, list]],
                 adjust: Callable[[int, list], list]) -> float | None:
    """How much the expected voluntary exits of a group change when the feature values of every member
    (key, values) are adjusted: the sum of the new risks ÷ the sum of today's risks (1 = no change)."""
    before = after = 0.0
    for key, values in rows:
        before += risk(values)
        after += risk(adjust(key, list(values)))
    return after / before if before else None


def rate_factor(model_factor: float, voluntary_share: float, strength: float = 1.0) -> float:
    """Factor on a department's exit rate: only the voluntary part of the exits responds to the model, and
    ``strength`` scales the effect (sensitivity check)."""
    return 1 - voluntary_share + voluntary_share * (1 + strength * (model_factor - 1))


def overtime_shift(units: list[Unit], baseline: Outcome, first: Outcome, starts: dict[int, int],
                   world: World) -> dict[int, float]:
    """Change of overtime hours per person a month in each department, averaged from its first change on,
    between the baseline and a first projection of the scenario (without behavioural effects)."""
    out = {}
    h = len(world.future)
    for u in units:
        start = max(starts.get(u.id, 0), 0)
        if start >= h:
            continue
        b, s = baseline.units[u.id], first.units[u.id]
        diffs = [s.overtime[t] / s.headcount[t] - b.overtime[t] / b.headcount[t]
                 for t in range(start, h) if b.headcount[t] > 0 and s.headcount[t] > 0]
        if diffs:
            shift = sum(diffs) / len(diffs)
            if abs(shift) >= 0.05:
                out[u.id] = shift
    return out
