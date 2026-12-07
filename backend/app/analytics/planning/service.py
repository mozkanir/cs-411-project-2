"""Workforce planning & forecasting (feature 3.2.2, FR-ANL-09…14).

Plans (FR-ANL-09) hold the business objectives: revenue growth, productivity, pay raises and
headcount targets of departments. HR and executives prepare drafts; an executive approves one,
which replaces the previously approved plan. Approved plans are locked; a copy can be edited.

The forecast is never stored (AD-15, AD-19). On every request the service reads the history
through the bulk service functions of Core HR, talent and analytics.business, measures what
the history says (attrition, hiring pace and lead time, availability, pay per head, bonuses,
revenue), and feeds it with the objectives into the pure models in ``forecast.py`` (AD-18):

    gather → measure (per department) → project supply → derive demand → plan hires
           → capacity and costs → aggregate for the scope → protect small groups → recommend

Only HR and executives use it: the forecast is about the whole company's staffing and pay.
"""

import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.analytics.business import service as business
from app.analytics.dashboard import kpis
from app.analytics.dashboard.schemas import Alert, Kpi
from app.analytics.planning import forecast as fc
from app.analytics.planning import repository as repo
from app.analytics.planning.models import PlanStatus, PlanTarget, WorkforcePlan
from app.analytics.planning.schemas import (
    Assumptions,
    DepartmentForecast,
    ExitBacktest,
    Forecast,
    ForecastMonth,
    ForecastScope,
    PlanIn,
    PlanOut,
    TargetOut,
)
from app.config import Settings
from app.core_hr.attendance import service as attendance
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.organization import service as organization
from app.core_hr.payroll import service as payroll
from app.database import utcnow
from app.errors import Conflict, NotFound, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.talent.recruitment import service as recruitment

DEFAULT_LEAD_DAYS = 45  # when there is no recruitment history yet
OVERTIME_MONTHS = 3     # overtime of the most recent months shows today's hidden demand
OVERTIME_SHARE = 0.04   # flag a department whose overtime is at least 1 FTE and 4 % of its people
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December"]


def _employed_on(person, day: date) -> bool:
    return person.hire_date <= day and (person.termination_date is None or person.termination_date > day)


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


# ====================================================================================
# Plans (FR-ANL-09)
# ====================================================================================

def _current_by_department(db: Session) -> Counter:
    today = date.today()
    return Counter(r.department_id for r in employees.workforce(db, today, today) if _employed_on(r, today))


def _plan_out(plan: WorkforcePlan, names: dict[int, str], current: Counter) -> PlanOut:
    targets = [TargetOut(department_id=t.department_id, department_name=names.get(t.department_id, ""),
                         headcount=t.headcount, current=current.get(t.department_id, 0)) for t in plan.targets]
    data = {c: getattr(plan, c) for c in PlanOut.model_fields if c != "targets"}
    return PlanOut(**data, targets=sorted(targets, key=lambda t: t.department_name))


def _context(db: Session) -> tuple[dict[int, str], Counter]:
    return {d.id: d.name for d in organization.list_departments(db)}, _current_by_department(db)


def _get(db: Session, plan_id: int) -> WorkforcePlan:
    plan = repo.get(db, plan_id)
    if plan is None:
        raise NotFound("Workforce plan not found")
    return plan


def headcount_today(db: Session) -> dict[int, int]:
    return dict(_current_by_department(db))


def list_plans(db: Session) -> list[PlanOut]:
    names, current = _context(db)
    return [_plan_out(p, names, current) for p in repo.list_all(db)]


def get_plan(db: Session, plan_id: int) -> PlanOut:
    return _plan_out(_get(db, plan_id), *_context(db))


def _apply(db: Session, plan: WorkforcePlan, data: PlanIn) -> None:
    other = repo.find_by_name(db, data.name)
    if other is not None and other.id != plan.id:
        raise Conflict(f"There is already a plan called '{data.name}'")
    known = {d.id for d in organization.list_departments(db)}
    ids = [t.department_id for t in data.targets]
    if len(set(ids)) != len(ids):
        raise ValidationFailed("Give each department at most one headcount target")
    if set(ids) - known:
        raise NotFound("Department not found")
    for column in ("name", "horizon_months", "revenue_growth_pct", "productivity_change_pct", "salary_increase_pct",
                   "salary_increase_month", "note"):
        setattr(plan, column, getattr(data, column))
    # Update targets in place: replacing the list would insert the new rows before deleting the old
    # ones and break the unique (plan, department) constraint.
    wanted = {t.department_id: t.headcount for t in data.targets}
    for target in list(plan.targets):
        if target.department_id in wanted:
            target.headcount = wanted.pop(target.department_id)
        else:
            plan.targets.remove(target)
    plan.targets.extend(PlanTarget(department_id=dep, headcount=n) for dep, n in wanted.items())


def create_plan(db: Session, actor, data: PlanIn) -> PlanOut:
    plan = WorkforcePlan(status=PlanStatus.DRAFT, created_by_name=actor.full_name)
    _apply(db, plan, data)
    repo.add(db, plan)
    audit.record(db, "workforce_plan.created", actor, "workforce_plan", plan.id, plan.name)
    db.commit()
    return get_plan(db, plan.id)


def update_plan(db: Session, actor, plan_id: int, data: PlanIn) -> PlanOut:
    plan = _get(db, plan_id)
    if plan.status != PlanStatus.DRAFT:
        raise Conflict("Only a draft can be changed; copy the plan to change it")
    _apply(db, plan, data)
    audit.record(db, "workforce_plan.updated", actor, "workforce_plan", plan.id, plan.name)
    db.commit()
    return get_plan(db, plan.id)


def copy_plan(db: Session, actor, plan_id: int) -> PlanOut:
    source = _get(db, plan_id)
    name, n = f"{source.name} (copy)", 2
    while repo.find_by_name(db, name):
        name, n = f"{source.name} (copy {n})", n + 1
    data = PlanIn(name=name[:120], horizon_months=source.horizon_months, revenue_growth_pct=source.revenue_growth_pct,
                  productivity_change_pct=source.productivity_change_pct,
                  salary_increase_pct=source.salary_increase_pct, salary_increase_month=source.salary_increase_month,
                  note=source.note, targets=[{"department_id": t.department_id, "headcount": t.headcount}
                                             for t in source.targets])
    return create_plan(db, actor, data)


def approve_plan(db: Session, actor, plan_id: int) -> PlanOut:
    """An executive approves a draft; the plan approved before is archived (one approved plan at a time)."""
    plan = _get(db, plan_id)
    if plan.status != PlanStatus.DRAFT:
        raise Conflict("Only a draft can be approved")
    for previous in repo.approved(db):
        previous.status = PlanStatus.ARCHIVED
    plan.status, plan.approved_by_name, plan.approved_at = PlanStatus.APPROVED, actor.full_name, utcnow()
    audit.record(db, "workforce_plan.approved", actor, "workforce_plan", plan.id, plan.name)
    bus.publish("workforce_plan.approved", db=db, actor=actor, plan_id=plan.id, plan_name=plan.name,
                approver_user_id=actor.id, approver_name=actor.full_name)
    db.commit()
    return get_plan(db, plan.id)


def delete_plan(db: Session, actor, plan_id: int) -> None:
    plan = _get(db, plan_id)
    if plan.status == PlanStatus.APPROVED:
        raise Conflict("The approved plan cannot be deleted; approve another plan first")
    audit.record(db, "workforce_plan.deleted", actor, "workforce_plan", plan.id, plan.name)
    repo.delete(db, plan)
    db.commit()


# ====================================================================================
# Forecast (FR-ANL-10…14)
# ====================================================================================

@dataclass
class _Dept:
    """What the history says about one department's own people, and its projections."""

    id: int
    current: int = 0
    exits: int = 0                 # in the history period
    person_months: float = 0.0     # in the history period
    average: float = 0.0           # average headcount of the history period
    past_hires: int = 0
    rate: float = 0.0              # monthly attrition, shrunk toward the company rate
    joining: list[int] = field(default_factory=list)  # signed hires per forecast month
    leaving: list[int] = field(default_factory=list)  # known exits per forecast month
    target: int | None = None
    demand: list[float] = field(default_factory=list)
    supply: list[float] = field(default_factory=list)
    supply_exits: list[float] = field(default_factory=list)
    plan: list[float] = field(default_factory=list)
    plan_exits: list[float] = field(default_factory=list)
    new_hires: list[float] = field(default_factory=list)
    base_cost: float | None = None
    bonus: dict[int, float] = field(default_factory=dict)  # per head, by calendar month
    overtime_fte: float | None = None


@dataclass
class _Objectives:
    basis: str
    plan: WorkforcePlan | None
    revenue_growth_pct: float
    productivity_change_pct: float
    salary_increase_pct: float
    salary_increase_month: int
    targets: dict[int, int]


def _objectives(plan: WorkforcePlan | None, revenue: dict, history, earlier, company_timeline) -> _Objectives:
    if plan is not None:
        return _Objectives("plan", plan, plan.revenue_growth_pct, plan.productivity_change_pct,
                           plan.salary_increase_pct, plan.salary_increase_month,
                           {t.department_id: t.headcount for t in plan.targets})
    # No plan: continue the trend of the history period against the period before it.
    growth = fc.change_percent((revenue[m] for m in history if m in revenue),
                               (revenue[m] for m in earlier if m in revenue))
    per_employee = {m: revenue[m] / company_timeline.average(m) for m in revenue if company_timeline.average(m)}
    productivity = fc.change_percent((per_employee[m] for m in history if m in per_employee),
                                     (per_employee[m] for m in earlier if m in per_employee))
    if growth is None or productivity is None:  # no business figures: headcount continues its own trend
        growth = fc.change_percent((company_timeline.average(m) for m in history),
                                   (company_timeline.average(m) for m in earlier)) or 0.0
        productivity = 0.0
    return _Objectives("trend", None, growth, productivity, 0.0, 1, {})


def _tree_order(departments, ids: set[int]) -> list[tuple[object, int]]:
    """Departments of ``ids`` in organization-chart order, with their depth."""
    children = defaultdict(list)
    for d in departments:
        children[d.parent_id].append(d)
    ordered = []

    def visit(parent_id, depth):
        for d in sorted(children[parent_id], key=lambda x: x.name):
            if d.id in ids:
                ordered.append((d, depth))
                visit(d.id, depth + 1)
            else:
                visit(d.id, depth)

    visit(None, 0)
    return ordered


@dataclass
class Measured:
    """Everything the history says, measured once for the whole company, and the projection of every
    department. The forecast aggregates it for a scope; scenario analysis (3.2.5) changes its inputs."""

    today: date
    plan: WorkforcePlan | None
    objectives: _Objectives
    horizon: int
    history: list
    earlier: list
    future: list
    departments: list
    records: list
    people_of: dict[int, list]
    revenue: dict
    company_timeline: kpis.Timeline
    depts: dict[int, _Dept]
    company_rate: float
    availability: dict[int, dict[int, list[float]]]  # {department: {calendar month: [scheduled, lost]}}
    overtime: Counter                                # overtime hours of the recent months, per department
    recent: set
    fte_hours: float | None                          # hours of a full-time month, in the recent months
    pay: dict
    paid_months: list
    cost_window: set
    company_base: float | None
    raises: list[float]
    hired: list[tuple[int | None, int, int | None]]  # (department, days to hire, days to fill) of past hires
    open_seats: Counter
    planned_seats: dict[int, int]

    def per_head(self, buckets) -> float | None:
        buckets = list(buckets)
        paid = sum(b[2] for b in buckets)
        return sum(b[0] - b[1] for b in buckets) / paid if paid else None

    def lead_time(self, scope_ids: set[int]) -> tuple[float | None, float]:
        """(average days from application to hire, lead time) of the past hires into the scope."""
        facts = [f for f in self.hired if f[0] in scope_ids]
        time_to_hire = kpis.mean(f[1] for f in facts)
        time_to_fill = kpis.mean(f[2] for f in facts if f[2] is not None)
        return time_to_hire, time_to_fill or time_to_hire or DEFAULT_LEAD_DAYS

    def voluntary_share(self, involuntary: set[str]) -> float:
        """Share of the history's exits that people chose (the rest the company decided)."""
        first, last = kpis.bounds(self.history[0])[0], kpis.bounds(self.history[-1])[1]
        left = [r for r in self.records if r.termination_date and first <= r.termination_date <= last]
        if not left:
            return 1.0
        return sum(1 for r in left if (r.termination_reason or "").strip() not in involuntary) / len(left)


def choose_plan(db: Session, plan_id: int | None = None, trend: bool = False) -> WorkforcePlan | None:
    """``plan_id``'s plan, no plan for the trend, otherwise the approved plan (None when there is none)."""
    if trend:
        return None
    return _get(db, plan_id) if plan_id else next(iter(repo.approved(db)), None)


def measure(db: Session, settings: Settings, plan: WorkforcePlan | None, horizon: int | None = None) -> Measured:
    """Gather the history through the other modules' services, measure it per department and project
    every department with the objectives of ``plan`` (the historical trend when None)."""
    cfg = settings.analytics.planning
    hours_per_day = settings.working_time.standard_hours_per_day
    today = date.today()
    h = horizon or (plan.horizon_months if plan else cfg.horizon_months)
    history = kpis.last_months(today, cfg.history_months)
    earlier = kpis.last_months(today, 2 * cfg.history_months)[:cfg.history_months]
    future = fc.next_months(today, h)
    hist_start, hist_end = kpis.bounds(history[0])[0], kpis.bounds(history[-1])[1]

    # ----- Gather -----
    departments = organization.list_departments(db)
    records = employees.workforce(db, kpis.bounds(earlier[0])[0], kpis.bounds(future[-1])[1])
    people_of: dict[int, list] = defaultdict(list)
    for r in records:
        people_of[r.department_id].append(r)
    revenue = {m: float(v) for m, v in business.revenue_by_month(db, earlier[0], history[-1]).items()}
    company_timeline = kpis.Timeline(records)
    objectives = _objectives(plan, revenue, history, earlier, company_timeline)
    ratio = fc.growth_ratio(objectives.revenue_growth_pct, objectives.productivity_change_pct)

    # ----- Measure and project every department (demand is company-wide, so all of them) -----
    total_exits = sum(company_timeline.left(*kpis.bounds(m)) for m in history)
    total_pm = sum(company_timeline.average(m) for m in history)
    company_rate = fc.monthly_rate(total_exits, total_pm) or 0.0
    month_bounds = [kpis.bounds(m) for m in future]
    depts: dict[int, _Dept] = {}
    for dep_id in set(people_of) | set(objectives.targets):
        people = people_of.get(dep_id, [])
        timeline = kpis.Timeline(people)
        d = _Dept(id=dep_id, current=sum(1 for p in people if _employed_on(p, today)))
        d.exits = sum(timeline.left(*kpis.bounds(m)) for m in history)
        d.person_months = sum(timeline.average(m) for m in history)
        d.average = d.person_months / len(history)
        d.past_hires = timeline.hired(hist_start, hist_end)
        d.rate = fc.shrunk_rate(d.exits, d.person_months, company_rate, cfg.shrinkage_person_months)
        d.joining = [sum(1 for p in people if p.hire_date > today and first <= p.hire_date <= last)
                     for first, last in month_bounds]
        d.leaving = [sum(1 for p in people if p.termination_date and p.termination_date > today
                         and first <= p.termination_date <= last) for first, last in month_bounds]
        d.target = objectives.targets.get(dep_id)
        level = d.target if d.target is not None else fc.required(d.average, ratio, h - 1, len(history))
        d.demand = fc.towards(d.current, level, h)
        d.supply, d.supply_exits, _ = fc.project(d.current, d.rate, d.joining, d.leaving)
        d.plan, d.plan_exits, d.new_hires = fc.project(d.current, d.rate, d.joining, d.leaving, d.demand)
        depts[dep_id] = d

    # ----- Capacity: availability by calendar month and recent overtime (FR-ANL-13) -----
    leave_by = defaultdict(list)
    for item in leave.approved_between(db, hist_start, hist_end):
        leave_by[item.employee_id].append(item)
    totals = {(t.employee_id, t.year, t.month): t
              for t in attendance.monthly_totals(db, settings, hist_start, hist_end)}
    tracked = sorted({(y, m) for (_e, y, m) in totals})
    recent = set(tracked[-OVERTIME_MONTHS:])
    workdays = kpis.Workdays(hist_start, hist_end)
    codes = set(settings.analytics.absence_leave_codes)
    availability: dict[int, dict[int, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    overtime = Counter()
    for dep_id, people in people_of.items():
        by_calendar = availability[dep_id]  # scheduled, lost
        for p in people:
            for m in history:
                span = kpis.employed_days(p.hire_date, p.termination_date, m)
                if span is None:
                    continue
                t = totals.get((p.id, *m))
                v = kpis.absence(workdays, span, leave_by.get(p.id, []), codes, t.days_present if t else 0,
                                 m in tracked)
                bucket = by_calendar[m[1]]
                bucket[0] += v["expected"] + v["planned_leave"]
                bucket[1] += v["absence_leave"] + v["planned_leave"] + v["unexcused"]
                if t and m in recent:
                    overtime[p.department_id] += t.overtime_hours
    fte_hours = None
    if recent:
        fte_hours = hours_per_day * sum(workdays.between(*kpis.bounds(m)) for m in recent) / len(recent)
        for d in depts.values():
            d.overtime_fte = round(overtime.get(d.id, 0) / len(recent) / fte_hours, 1)

    # ----- Pay per head and bonuses from approved payroll (FR-ANL-14) -----
    department_of = {r.id: r.department_id for r in records}
    pay: dict[tuple[int, tuple[int, int]], list[float]] = defaultdict(lambda: [0.0, 0.0, 0])  # gross, bonuses, paid
    for c in payroll.approved_costs(db, history[0], history[-1]):
        dep = department_of.get(c.employee_id)
        if dep is not None:
            bucket = pay[(dep, (c.year, c.month))]
            bucket[0] += float(c.gross)
            bucket[1] += float(c.bonuses)
            bucket[2] += 1
    paid_months = sorted({m for (_d, m) in pay})
    cost_window = set(paid_months[-cfg.cost_months:])

    def per_head(buckets) -> float | None:
        buckets = list(buckets)
        paid = sum(b[2] for b in buckets)
        return sum(b[0] - b[1] for b in buckets) / paid if paid else None

    company_base = per_head(b for (_d, m), b in pay.items() if m in cost_window)
    for d in depts.values():
        d.base_cost = per_head(b for (dep, m), b in pay.items() if dep == d.id and m in cost_window) or company_base
        by_month = defaultdict(lambda: [0.0, 0])
        for (dep, m), b in pay.items():
            if dep == d.id:
                by_month[m[1]][0] += b[1]
                by_month[m[1]][1] += b[2]
        d.bonus = {cm: bonus / paid for cm, (bonus, paid) in by_month.items() if paid}
    raises = fc.raise_factors(future, objectives.salary_increase_month, objectives.salary_increase_pct)

    # ----- Recruitment lead time and open seats -----
    position_department = {p.id: p.department_id for p in organization.list_positions(db)}
    window = _utc(hist_start), _utc(hist_end + timedelta(days=1))
    requisitions = recruitment.requisition_facts(db)
    decided = {r.requisition_id: r.decided_at for r in requisitions}
    hired = [(position_department.get(f.position_id), (f.hired_at - f.applied_at).days,
              (f.hired_at - decided[f.requisition_id]).days if decided.get(f.requisition_id) else None)
             for f in recruitment.application_facts(db, settings, *window) if f.hired_at]
    open_seats = Counter()
    for r in requisitions:
        if r.status == "approved" and r.filled < r.seats:
            open_seats[position_department.get(r.position_id)] += r.seats - r.filled
    planned_seats = {row.department_id: row.planned for row in organization.headcount_report(db).departments}
    return Measured(
        today=today, plan=plan, objectives=objectives, horizon=h, history=history, earlier=earlier, future=future,
        departments=departments, records=records, people_of=people_of, revenue=revenue,
        company_timeline=company_timeline, depts=depts, company_rate=company_rate, availability=availability,
        overtime=overtime, recent=recent, fte_hours=fte_hours, pay=pay, paid_months=paid_months,
        cost_window=cost_window, company_base=company_base, raises=raises, hired=hired, open_seats=open_seats,
        planned_seats=planned_seats)


def forecast(db: Session, settings: Settings, user, department_id: int | None = None, plan_id: int | None = None,
             horizon: int | None = None, trend: bool = False) -> Forecast:
    """The forecast for the company or a department: with ``plan_id``, that plan; with ``trend``, no plan;
    otherwise the approved plan, or the historical trend when no plan is approved."""
    cfg = settings.analytics.planning
    k_min = settings.analytics.min_group_size
    hours_per_day = settings.working_time.standard_hours_per_day
    plan = choose_plan(db, plan_id, trend)
    if department_id is not None:
        organization.get_department(db, department_id)  # 404 before the work
    ms = measure(db, settings, plan, horizon)
    today, h, history, earlier, future = ms.today, ms.horizon, ms.history, ms.earlier, ms.future
    departments, people_of, revenue, depts = ms.departments, ms.people_of, ms.revenue, ms.depts
    company_timeline, objectives, raises, pay = ms.company_timeline, ms.objectives, ms.raises, ms.pay
    month_bounds = [kpis.bounds(m) for m in future]
    hist_start, hist_end = kpis.bounds(history[0])[0], kpis.bounds(history[-1])[1]

    if department_id is not None:
        root = organization.get_department(db, department_id)
        scope_ids = kpis.subtree(departments, root.id)
        label = root.name + (" with sub-departments" if len(scope_ids) > 1 else "")
    else:
        scope_ids, label = {d.id for d in departments}, "Whole company"
    company = department_id is None
    in_scope = [d for d in depts.values() if d.id in scope_ids]
    scope_people = [p for d in in_scope for p in people_of.get(d.id, [])]
    scope_timeline = kpis.Timeline(scope_people)
    current = sum(d.current for d in in_scope)
    small = current < k_min

    # ----- Capacity of the scope -----
    by_calendar: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for d in in_scope:
        for cm, (scheduled_days, lost) in ms.availability.get(d.id, {}).items():
            by_calendar[cm][0] += scheduled_days
            by_calendar[cm][1] += lost
    scheduled = sum(b[0] for b in by_calendar.values())
    overall = 1 - sum(b[1] for b in by_calendar.values()) / scheduled if scheduled else None
    availability = {cm: 1 - b[1] / b[0] for cm, b in by_calendar.items() if b[0]}

    paid_months, cost_window = ms.paid_months, ms.cost_window
    per_head = ms.per_head
    has_costs = ms.company_base is not None

    def cost(path_of, k: int) -> float:
        cm = future[k][1]
        return sum(fc.monthly_cost(path_of(d)[k], d.base_cost or 0, d.bonus.get(cm, 0.0), raises[k]) for d in in_scope)

    time_to_hire, lead_days = ms.lead_time(scope_ids)
    open_seats, planned_seats = ms.open_seats, ms.planned_seats

    # ----- Aggregate for the scope -----
    def total(attribute: str) -> list[float]:
        return [sum(getattr(d, attribute)[k] for d in in_scope) for k in range(h)]

    supply, supply_exits, plan_path = total("supply"), total("supply_exits"), total("plan")
    demand, new_hires, plan_exits = total("demand"), total("new_hires"), total("plan_exits")
    joining = [sum(d.joining[k] for d in in_scope) for k in range(h)]
    low, high = fc.ranges(supply, supply_exits, cfg.interval_z)
    revenue_future = (fc.revenue_forecast(revenue, history, future, objectives.revenue_growth_pct) if company
                      else [None] * h)

    months = []
    for m in history:
        first, last = kpis.bounds(m)
        gross = sum(b[0] for (dep, pm), b in pay.items() if pm == m and dep in scope_ids)
        has_pay = m in paid_months and not small
        rev = revenue.get(m) if company else None
        months.append(ForecastMonth(
            month=kpis.label(m), forecast=False, headcount=scope_timeline.headcount(last),
            hires=scope_timeline.hired(first, last), exits=scope_timeline.left(first, last),
            supply=None, supply_low=None, supply_high=None, demand=None, plan=None, new_hires=None,
            committed_hires=None, expected_exits=None, available_fte=None, capacity_hours=None,
            labor_cost=round(gross, 2) if has_pay else None, labor_cost_no_hiring=None, revenue=rev,
            labor_cost_share=kpis.rate(gross, rev) if has_pay and rev else None,
        ))
    for k, m in enumerate(future):
        first, last = kpis.bounds(m)
        avail = None if small else availability.get(m[1], overall)
        fte = plan_path[k] * avail if avail is not None else None
        days = sum(1 for i in range((last - first).days + 1) if (first + timedelta(days=i)).weekday() < 5)
        cost_plan = cost(lambda d: d.plan, k) if has_costs and not small else None
        rev = revenue_future[k]
        months.append(ForecastMonth(
            month=kpis.label(m), forecast=True, headcount=None, hires=None, exits=None,
            supply=round(supply[k], 1), supply_low=round(low[k], 1), supply_high=round(high[k], 1),
            demand=round(demand[k], 1), plan=round(plan_path[k], 1), new_hires=round(new_hires[k], 1),
            committed_hires=joining[k], expected_exits=round(plan_exits[k], 1),
            available_fte=round(fte, 1) if fte is not None else None,
            capacity_hours=round(fte * days * hours_per_day, 0) if fte is not None else None,
            labor_cost=round(cost_plan, 2) if cost_plan is not None else None,
            labor_cost_no_hiring=round(cost(lambda d: d.supply, k), 2) if cost_plan is not None else None,
            revenue=round(rev, 0) if rev is not None else None,
            labor_cost_share=kpis.rate(cost_plan, rev) if cost_plan is not None and rev else None,
        ))

    # ----- Departments (FR-ANL-12) -----
    rows = []
    for dep, depth in _tree_order(departments, {d.id for d in in_scope}):
        d = depts[dep.id]
        if not (d.current or d.target is not None or d.plan[-1] >= 0.5):
            continue
        hidden = d.current < k_min
        new_total = sum(d.new_hires)
        seats = open_seats.get(d.id, 0)
        # The month in which the hires needed so far exceed the open seats; recruiting takes the lead time.
        first = fc.first_need(d.new_hires, seats + 0.5)
        start_by = kpis.bounds(future[first])[0] - timedelta(days=round(lead_days)) if first is not None else None
        uncovered = max(new_total - seats, 0)
        # Hires due before a requisition opened today could be filled, beyond the open seats.
        due_soon = sum(n for (first_day, _l), n in zip(month_bounds, d.new_hires)
                       if first_day <= today + timedelta(days=lead_days)) - seats
        per_month = (new_total + sum(d.joining)) / h
        past = d.past_hires / len(history)
        row = DepartmentForecast(
            department_id=d.id, name=dep.name, parent_id=dep.parent_id, depth=depth, current=d.current,
            target=d.target, demand_end=round(d.demand[-1], 1), supply_end=round(d.supply[-1], 1),
            plan_end=round(d.plan[-1], 1), planned_seats=planned_seats.get(d.id, 0),
            expected_exits=round(sum(d.plan_exits), 1), new_hires=round(new_total, 1),
            committed_hires=sum(d.joining), open_seats=open_seats.get(d.id, 0), uncovered_hires=round(uncovered, 1),
            hires_per_month=round(per_month, 2), past_hires_per_month=round(past, 2),
            attrition_rate=fc.annual_percent(d.rate),
            overtime_fte=None if hidden else d.overtime_fte,
            cost_per_head=None if hidden or d.base_cost is None else round(d.base_cost, 0),
            cost_end=None if hidden or not has_costs else round(
                fc.monthly_cost(d.plan[-1], d.base_cost or 0, d.bonus.get(future[-1][1], 0.0), raises[-1]), 0),
            start_recruiting_by=start_by, suppressed=hidden,
        )
        flags = []
        if hidden:  # small groups are not flagged: one exit would look like a crisis (as on the dashboard)
            rows.append(row)
            continue
        if due_soon >= 1:
            flags.append("late")
        elif uncovered >= 1 and start_by:
            flags.append("gap")
        if fc.pace_gap(per_month, past, cfg.hiring_pace_factor):
            flags.append("pace")
        if row.overtime_fte is not None and row.overtime_fte >= max(1, OVERTIME_SHARE * row.current):
            flags.append("overtime")
        if row.planned_seats and max(row.demand_end, row.plan_end) >= row.planned_seats + 1:
            flags.append("seats")
        if row.supply_end >= row.demand_end + 1:
            flags.append("surplus")
        row.flags = flags
        rows.append(row)

    # ----- Backtest of the exit forecast -----
    backtest = None
    earlier_pm = sum(scope_timeline.average(m) for m in earlier)
    if earlier_pm:
        earlier_exits = sum(scope_timeline.left(*kpis.bounds(m)) for m in earlier)
        predicted = earlier_exits / earlier_pm * sum(scope_timeline.average(m) for m in history)
        actual = sum(scope_timeline.left(*kpis.bounds(m)) for m in history)
        backtest = ExitBacktest(period=f"{kpis.label(history[0])} – {kpis.label(history[-1])}",
                                predicted=round(predicted, 1), actual=actual,
                                error_pct=kpis.rate(predicted - actual, actual))

    scope_pm = sum(d.person_months for d in in_scope)
    scope_rate = sum(d.rate * d.person_months for d in in_scope) / scope_pm if scope_pm else None
    known_revenue = [m for m in history if m in revenue]
    revenue_per_employee = None
    if company and known_revenue:
        heads = sum(company_timeline.average(m) for m in known_revenue)
        revenue_per_employee = round(sum(revenue[m] for m in known_revenue) / heads, 0) if heads else None
    scope_base = per_head(b for (dep, m), b in pay.items() if m in cost_window and dep in scope_ids)
    assumptions = Assumptions(
        basis=objectives.basis, plan_id=plan.id if plan else None, plan_name=plan.name if plan else None,
        plan_status=plan.status if plan else None, horizon_months=h,
        history=f"{kpis.label(history[0])} – {kpis.label(history[-1])}",
        revenue_growth_pct=round(objectives.revenue_growth_pct, 1),
        productivity_change_pct=round(objectives.productivity_change_pct, 1),
        salary_increase_pct=objectives.salary_increase_pct, salary_increase_month=objectives.salary_increase_month,
        attrition_rate=fc.annual_percent(scope_rate),
        past_hires_per_month=round(scope_timeline.hired(hist_start, hist_end) / len(history), 1),
        time_to_hire_days=time_to_hire, lead_time_days=round(lead_days, 0),
        availability=None if small or overall is None else round(100 * overall, 1),
        cost_per_head=None if small or scope_base is None else round(scope_base, 0),
        revenue_per_employee=revenue_per_employee, interval=fc.interval_share(cfg.interval_z),
    )
    kpi_list = _kpis(h, current, supply, demand, plan_path, new_hires, plan_exits, joining, open_seats, scope_ids,
                     months, history, future, assumptions, small, company)
    recommendations = _recommendations(assumptions, rows, months, future, lead_days, small, company, today, cfg,
                                       backtest)
    return Forecast(
        scope=ForecastScope(label=label, department_id=department_id, company=company, employees=current,
                            min_group_size=k_min),
        assumptions=assumptions, history_months=[kpis.label(m) for m in history],
        forecast_months=[kpis.label(m) for m in future], kpis=kpi_list, months=months, departments=rows,
        recommendations=recommendations, backtest=backtest, as_of=today, generated_at=utcnow(),
    )


# ---------- KPI row ----------

def _kpis(h, current, supply, demand, plan_path, new_hires, plan_exits, joining, open_seats, scope_ids, months,
          history, future, a: Assumptions, small, company) -> list[Kpi]:
    hist_points = [p for p in months if not p.forecast]
    fut_points = [p for p in months if p.forecast]
    end = kpis.label(future[-1])
    actual_exits = sum(p.exits for p in hist_points)
    seats = sum(n for dep, n in open_seats.items() if dep in scope_ids)
    items = [
        Kpi(key="headcount", label="Headcount with the plan", value=round(plan_path[-1]), note=end, previous=current,
            compared_to="today", trend=[p.headcount for p in hist_points] + [p.plan for p in fut_points]),
        Kpi(key="demand", label="Required headcount", value=round(demand[-1]), note=end, previous=current,
            compared_to="today", trend=[None] * len(hist_points) + [p.demand for p in fut_points]),
        Kpi(key="new_hires", label="Hires needed", value=round(sum(new_hires)),
            note=f"{sum(joining)} already signed · {seats} open seats", trend=[None] * len(hist_points) + new_hires),
        Kpi(key="exits", label="Expected exits", value=round(sum(plan_exits)), better="down",
            note=f"{a.attrition_rate:g} % a year" if a.attrition_rate is not None else None,
            previous=actual_exits if h == len(history) else None,
            compared_to="last 12 months" if h == len(history) else None,
            trend=[p.exits for p in hist_points] + [p.expected_exits for p in fut_points]),
    ]
    n = min(12, h)
    cost_next = [p.labor_cost for p in fut_points[:n]]
    # The last 12 months, scaled to n months; a month without an approved run yet is left out.
    cost_past = [p.labor_cost for p in hist_points[-12:] if p.labor_cost is not None]
    if a.cost_per_head is not None or small:
        items.append(Kpi(
            key="labor_cost", label=f"Labor cost, next {n} months", unit="TRY", suppressed=small,
            value=round(sum(cost_next), 0) if None not in cost_next else None,
            previous=round(sum(cost_past) / len(cost_past) * n, 0) if len(cost_past) >= n / 2 else None,
            compared_to=(f"the {n} months before" if len(cost_past) == n
                         else f"the last {len(cost_past)} paid months, scaled"),
            note="gross pay with the plan", trend=[p.labor_cost for p in months]))
    revenue_next = [p.revenue for p in fut_points[:n]]
    if company and not small and None not in cost_next and None not in revenue_next and cost_next:
        past = [p for p in hist_points[-n:] if p.labor_cost is not None and p.revenue]
        items.append(Kpi(
            key="cost_share", label="Labor cost ÷ revenue", unit="%", better="down",
            value=kpis.rate(sum(cost_next), sum(revenue_next)), note=f"next {n} months",
            previous=kpis.rate(sum(p.labor_cost for p in past), sum(p.revenue for p in past)) if past else None,
            compared_to="last 12 months", trend=[p.labor_cost_share for p in months]))
    else:
        ftes = [p.available_fte for p in fut_points]
        items.append(Kpi(
            key="available_fte", label="Available FTE", suppressed=small,
            value=kpis.mean(ftes, 1) if None not in ftes else None, note="average over the horizon",
            previous=round(current * a.availability / 100, 1) if a.availability is not None else None,
            compared_to="today", trend=[None] * len(hist_points) + ftes))
    return items


# ---------- Recommendations ----------

def _plural(count: float, word: str) -> str:
    count = round(count)
    return f"{count} {word}" if count == 1 else f"{count} {word}s" if not word.endswith("person") else \
        f"{count} {word[:-6]}people"


def _recommendations(a: Assumptions, rows, months, future, lead_days, small, company, today, cfg,
                     backtest: ExitBacktest | None) -> list[Alert]:
    alerts = []
    if backtest and backtest.error_pct is not None and abs(backtest.error_pct) >= 25 and backtest.actual >= 5:
        trend = "rising" if backtest.error_pct < 0 else "falling"
        alerts.append(Alert(level="warning" if backtest.error_pct < 0 else "info", indicator="Attrition", message=(
            f"Attrition is {trend}: the rate of the year before predicted {backtest.predicted:.0f} exits for "
            f"{backtest.period}, there were {backtest.actual}. The forecast uses the latest year.")))
    if a.basis == "trend":
        alerts.append(Alert(level="info", indicator="Plan", message=(
            f"No approved workforce plan: the forecast continues the trend of {a.history} "
            f"(revenue {a.revenue_growth_pct:+g} %, revenue per employee {a.productivity_change_pct:+g} % a year).")))
    for r in rows:
        for flag in r.flags:
            if flag == "late":
                alerts.append(Alert(level="critical", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name}: start recruiting now. {_plural(r.new_hires, 'hire')} needed by "
                    f"{_month_name(kpis.label(future[-1]))}, {_plural(r.open_seats, 'seat')} open; "
                    f"filling a seat takes about {lead_days:.0f} days.")))
            elif flag == "gap":
                alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name}: request {_plural(r.uncovered_hires, 'more person')} "
                    + ("now" if r.start_recruiting_by <= today else f"by {r.start_recruiting_by:%d %b %Y}")
                    + f" ({_plural(r.new_hires, 'hire')} needed, "
                    f"{_plural(r.open_seats, 'seat')} open).")))
            elif flag == "pace":
                alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name} must hire {r.hires_per_month:.1f} a month, more than "
                    f"{cfg.hiring_pace_factor:g} × its pace of the last {len(months) - len(future)} months "
                    f"({r.past_hires_per_month:.1f}).")))
            elif flag == "overtime":
                alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name}: recent overtime equals {r.overtime_fte:g} full-time people a month; "
                    f"hiring would relieve the team.")))
            elif flag == "seats":
                need = max(r.demand_end, r.plan_end)
                alerts.append(Alert(level="info", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name} needs {need:.0f} people but has {r.planned_seats} planned seats: "
                    f"raise the planned headcount of its positions.")))
            elif flag == "surplus":
                alerts.append(Alert(level="info", indicator=r.name, department_id=r.department_id, message=(
                    f"{r.name}: even without new hires {r.supply_end:.0f} people stay, "
                    f"{r.supply_end - r.demand_end:.0f} more than needed; replace leavers selectively.")))
    future_points = [p for p in months if p.forecast]
    if not small:
        fte = [(p.available_fte / p.plan, p.month) for p in future_points if p.available_fte and p.plan]
        if fte:
            share, month = min(fte)
            if share < 0.97:
                alerts.append(Alert(level="info", indicator="Capacity", message=(
                    f"Capacity is lowest in {_month_name(month)}: {100 * share:.0f} % of working time is available "
                    f"(leave and absence of the same month last year).")))
    if company and not small:
        share_now = [p.labor_cost_share for p in months if not p.forecast and p.labor_cost_share is not None]
        share_next = [p.labor_cost_share for p in future_points[:12] if p.labor_cost_share is not None]
        if share_now and share_next:
            before, after = sum(share_now) / len(share_now), sum(share_next) / len(share_next)
            if after - before >= 2:
                alerts.append(Alert(level="warning", indicator="Costs", message=(
                    f"Labor cost would rise to {after:.1f} % of revenue (now {before:.1f} %): "
                    f"pay raises grow faster than revenue per employee.")))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(alerts, key=lambda x: (order[x.level], x.department_id is not None))


def _month_name(label: str) -> str:
    year, month = label.split("-")
    return f"{MONTH_NAMES[int(month) - 1]} {year}"


# ---------- Export ----------

def _cell(value) -> str:
    return "" if value is None else str(value)


def forecast_csv(db: Session, settings: Settings, user, department_id: int | None = None, plan_id: int | None = None,
                 horizon: int | None = None, trend: bool = False) -> tuple[str, str]:
    """Assumptions, indicators, months and departments of the forecast as CSV. Exports are audited."""
    data = forecast(db, settings, user, department_id, plan_id, horizon, trend)
    a = data.assumptions
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Workforce forecast", data.scope.label, "as of", data.as_of.isoformat()])
    writer.writerow(["basis", a.plan_name or "historical trend", "revenue growth %", a.revenue_growth_pct,
                     "productivity change %", a.productivity_change_pct, "salary increase %", a.salary_increase_pct,
                     "in month", a.salary_increase_month])
    writer.writerow([])
    writer.writerow(["indicator", "value", "unit", "note", "previous", "compared_to"])
    for k in data.kpis:
        writer.writerow([k.label, "hidden" if k.suppressed else _cell(k.value), k.unit, _cell(k.note),
                         _cell(k.previous), _cell(k.compared_to)])
    writer.writerow([])
    columns = ["month", "forecast", "headcount", "hires", "exits", "supply", "supply_low", "supply_high", "demand",
               "plan", "new_hires", "committed_hires", "expected_exits", "available_fte", "capacity_hours",
               "labor_cost", "labor_cost_no_hiring", "revenue", "labor_cost_share"]
    writer.writerow(columns)
    for point in data.months:
        writer.writerow([_cell(getattr(point, c)) for c in columns])
    writer.writerow([])
    columns = ["name", "current", "target", "demand_end", "supply_end", "plan_end", "planned_seats", "expected_exits",
               "new_hires", "committed_hires", "open_seats", "uncovered_hires", "hires_per_month",
               "past_hires_per_month", "attrition_rate", "overtime_fte", "cost_per_head", "cost_end",
               "start_recruiting_by"]
    writer.writerow(["department", *columns[1:]])
    for row in data.departments:
        writer.writerow([_cell(getattr(row, c)) for c in columns])
    audit.record(db, "analytics.forecast_exported", user, "department" if department_id else None, department_id,
                 f"{data.scope.label}, {a.plan_name or 'trend'}")
    db.commit()
    return f"workforce-forecast-{data.as_of.isoformat()}.csv", out.getvalue()
