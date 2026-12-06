"""HR analytics dashboard (FR-ANL-01…08).

The dashboard owns no data (AD-15). On every request it reads the facts it needs through the
bulk service functions of Core HR (employment, attendance, leave, payroll, organization),
the talent module (recruitment, performance, succession) and its own business figures, and
turns them into indicators with the pure functions in ``kpis.py``. The figures are therefore
always current: an approved payroll run or a new hire shows up on the next page load.

Scope (FR-ANL-01, NFR-PRV-08):
- HR and executives see the whole company or one department with its sub-departments,
  including labor costs; revenue figures belong to the whole company only.
- A manager sees their own organization (direct and indirect reports), without labor costs
  and revenue, because those would reveal the pay of a small team.
- Absence, pay, overtime and performance figures of a group smaller than ``min_group_size``
  are not shown at all; headcount, hires and exits are not sensitive and are always shown.
"""

import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.analytics.business import service as business
from app.analytics.dashboard import kpis
from app.analytics.dashboard.schemas import (
    AbsenceSection,
    Alert,
    Band,
    Dashboard,
    DepartmentCost,
    DepartmentRow,
    FunnelStage,
    HeadcountSection,
    Kpi,
    LaborCostSection,
    MonthPoint,
    Period,
    ProductivitySection,
    RecruitmentSection,
    Scope,
    Targets,
    TurnoverSection,
)
from app.config import Settings
from app.core_hr.attendance import service as attendance
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.organization import service as organization
from app.core_hr.payroll import service as payroll
from app.database import utcnow
from app.errors import PermissionDenied
from app.platform.audit import service as audit
from app.platform.roles import Role
from app.talent.career import service as career
from app.talent.performance import service as performance
from app.talent.recruitment import service as recruitment

SEE_ALL = (Role.HR, Role.EXECUTIVE)
ACTIVE = "active"
ARRANGEMENTS = {"on_site": "On-site", "hybrid": "Hybrid", "remote": "Remote", "flexible": "Flexible hours"}
STAGE_LABELS = {"applied": "Applied", "screening": "Screening", "interview": "Interview", "offer": "Offer",
                "hired": "Hired"}


# ---------- Scope ----------

@dataclass
class _Scope:
    label: str
    department_id: int | None
    manager_scope: bool
    people: list  # WorkforceRecord of everyone in scope employed during the analysed window
    department_ids: set[int]
    can_see_costs: bool
    company: bool


def _subtree(departments, root_id: int) -> set[int]:
    children = defaultdict(list)
    for d in departments:
        children[d.parent_id].append(d.id)
    found, stack = set(), [root_id]
    while stack:
        current = stack.pop()
        found.add(current)
        stack.extend(children[current])
    return found


def _reports(records, manager_id: int) -> list:
    """Direct and indirect reports of a manager, along the current reporting lines."""
    by_manager = defaultdict(list)
    for r in records:
        by_manager[r.manager_id].append(r)
    found, stack, seen = [], [manager_id], {manager_id}
    while stack:
        for r in by_manager[stack.pop()]:
            if r.id not in seen:
                seen.add(r.id)
                found.append(r)
                stack.append(r.id)
    return found


def _resolve_scope(db: Session, user, department_id: int | None, records, departments) -> _Scope:
    department = organization.get_department(db, department_id) if department_id else None
    if user.has_any_role(*SEE_ALL):
        if department is None:
            return _Scope("Whole company", None, False, records, {d.id for d in departments}, True, True)
        ids = _subtree(departments, department.id)
        label = department.name + (" with sub-departments" if len(ids) > 1 else "")
        return _Scope(label, department.id, False, [r for r in records if r.department_id in ids], ids, True, False)

    me = employees.viewer_record(db, user) if user.has_any_role(Role.MANAGER) else None
    if me is None:
        raise PermissionDenied("The HR dashboard is for HR, executives and managers")
    people = _reports(records, me.id)
    if not people:
        raise PermissionDenied("Nobody reports to you yet, so there is no organization to analyse")
    label = "Your organization"
    if department is not None:
        ids = _subtree(departments, department.id)
        people = [r for r in people if r.department_id in ids]
        label += f" in {department.name}"
    ids = {r.department_id for r in people if r.status == ACTIVE} or {r.department_id for r in people}
    return _Scope(label, department_id, True, people, ids, False, False)


def _employed_on(person, day: date) -> bool:
    return person.hire_date <= day and (person.termination_date is None or person.termination_date > day)


def _utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone.utc)


def _add(bucket: dict, values: dict) -> None:
    for key, value in values.items():
        bucket[key] = bucket.get(key, 0) + value


# ---------- The dashboard ----------

def dashboard(db: Session, settings: Settings, user, department_id: int | None = None,
              months: int | None = None) -> Dashboard:
    cfg = settings.analytics
    n = months or cfg.trend_months
    k = cfg.min_group_size
    targets = cfg.targets
    today = date.today()

    # The window reaches back far enough for rolling 12-month figures and their comparison.
    ext = kpis.last_months(today, max(n + 23, 2 * n))
    trend_months = ext[-n:]
    last_month = ext[-1]
    period_start, period_end = kpis.bounds(trend_months[0])[0], kpis.bounds(last_month)[1]
    year_months, prev_year_months = ext[-12:], ext[-24:-12]
    year_start = kpis.bounds(year_months[0])[0]

    departments = organization.list_departments(db)
    records = employees.workforce(db, kpis.bounds(ext[0])[0], today)
    scope = _resolve_scope(db, user, department_id, records, departments)
    people = scope.people
    active = [p for p in people if p.status == ACTIVE]
    small = len(active) < k
    timeline = kpis.Timeline(people)
    by_department: dict[int, list] = defaultdict(list)
    for p in people:
        by_department[p.department_id].append(p)

    # ----- Attendance and leave: absence, overtime and worked hours (FR-ANL-04) -----
    abs_months = ext[-(n + 1):]
    abs_start = kpis.bounds(abs_months[0])[0]
    leave_by = defaultdict(list)
    for item in leave.approved_between(db, abs_start, period_end):
        leave_by[item.employee_id].append(item)
    totals = {(t.employee_id, t.year, t.month): t for t in attendance.monthly_totals(db, settings, abs_start, period_end)}
    tracked = {(year, month) for (_eid, year, month) in totals}  # months in which attendance was recorded
    workdays = kpis.Workdays(abs_start, period_end)
    codes = set(cfg.absence_leave_codes)
    month_acc: dict = defaultdict(dict)
    dept_acc: dict = defaultdict(dict)
    for p in people:
        for m in abs_months:
            span = kpis.employed_days(p.hire_date, p.termination_date, m)
            if span is None:
                continue
            t = totals.get((p.id, *m))
            values = kpis.absence(workdays, span, leave_by.get(p.id, []), codes, t.days_present if t else 0, m in tracked)
            values.update(people=1, present=t.days_present if t else 0, worked=t.worked_hours if t else 0,
                          overtime=t.overtime_hours if t else 0)
            _add(month_acc[m], values)
            if m == last_month:
                _add(dept_acc[p.department_id], values)

    def absenteeism(bucket, month) -> float | None:
        if month not in tracked or not bucket:
            return None
        return kpis.rate(bucket["absence_leave"] + bucket["unexcused"], bucket["expected"], 2)

    def overtime_per_employee(bucket, month) -> float | None:
        return round(bucket["overtime"] / bucket["people"], 1) if month in tracked and bucket.get("people") else None

    def worked_per_day(bucket, month) -> float | None:
        return round(bucket["worked"] / bucket["present"], 2) if month in tracked and bucket.get("present") else None

    # ----- Labor costs from approved payroll runs (FR-ANL-06) -----
    cost_acc: dict = defaultdict(dict)
    dept_cost_acc: dict = defaultdict(dict)
    if scope.can_see_costs:
        department_of = {p.id: p.department_id for p in people}
        for c in payroll.approved_costs(db, abs_months[0], last_month):
            dept = department_of.get(c.employee_id)
            if dept is None:
                continue
            values = {"gross": float(c.gross), "overtime": float(c.overtime_pay), "bonuses": float(c.bonuses),
                      "paid": 1}
            _add(cost_acc[(c.year, c.month)], values)
            _add(dept_cost_acc[(dept, (c.year, c.month))], values)
    cost_month = max(cost_acc) if cost_acc else None
    cost_previous = kpis.previous(cost_month) if cost_month else None

    # ----- Revenue (FR-ANL-07): company-wide figures only -----
    revenue = business.revenue_by_month(db, ext[0], last_month) if scope.company and scope.can_see_costs else {}

    def revenue_per_employee(months_) -> float | None:
        with_data = [m for m in months_ if m in revenue]
        average = kpis.mean((timeline.average(m) for m in with_data), 4)
        if not with_data or not average:
            return None
        return round(float(sum(revenue[m] for m in with_data)) / len(with_data) * 12 / average, 0)

    # ----- Recruitment (FR-ANL-05) -----
    position_department = {p.id: p.department_id for p in organization.list_positions(db)}

    def in_scope(position_id: int) -> bool:
        return position_department.get(position_id) in scope.department_ids

    cur_start, cur_end = _utc(period_start), _utc(period_end + timedelta(days=1))
    prev_start = _utc(kpis.bounds(ext[-2 * n])[0])
    facts = [f for f in recruitment.application_facts(db, settings, prev_start, cur_end) if in_scope(f.position_id)]
    received = [f for f in facts if cur_start <= f.applied_at < cur_end]
    hired = [f for f in facts if f.hired_at and cur_start <= f.hired_at < cur_end]
    prev_hired = [f for f in facts if f.hired_at and prev_start <= f.hired_at < cur_start]
    requisitions = [r for r in recruitment.requisition_facts(db) if in_scope(r.position_id)]
    req_by_id = {r.requisition_id: r for r in requisitions}

    # ----- Performance and goals (FR-ANL-07) -----
    ratings = performance.latest_ratings(db)
    goal_cycle, goals = performance.current_goal_progress(db)

    def average_rating(group) -> tuple[float | None, int]:
        values = [ratings[p.id] for p in group if p.id in ratings]
        return kpis.mean(values, 2), len(values)

    def goal_attainment(group) -> tuple[float | None, int]:
        values = [goals[p.id] for p in group if goals.get(p.id) is not None]
        return kpis.mean(values, 0), len(values)

    # ----- Sections -----
    report = organization.headcount_report(db)
    headcount = _headcount_section(db, report, scope, active, timeline, period_start, period_end, today, small)
    turnover = _turnover_section(people, timeline, year_months, prev_year_months, year_start, period_end)

    last_bucket, prev_bucket = month_acc.get(last_month, {}), month_acc.get(abs_months[-2], {})
    absence = AbsenceSection(
        month=kpis.label(last_month), suppressed=small,
        rate=None if small else absenteeism(last_bucket, last_month),
        previous_rate=None if small else absenteeism(prev_bucket, abs_months[-2]),
        absence_leave_days=None if small else int(last_bucket.get("absence_leave", 0)),
        unexcused_days=None if small else int(last_bucket.get("unexcused", 0)),
        planned_leave_days=None if small else int(last_bucket.get("planned_leave", 0)),
        expected_days=None if small else int(last_bucket.get("expected", 0)),
        overtime_hours=None if small else round(last_bucket.get("overtime", 0), 1),
    )

    recruiting = _recruitment_section(settings, received, hired, prev_hired, requisitions, req_by_id)

    labor = None
    if scope.can_see_costs:
        labor = _labor_section(cost_acc, dept_cost_acc, cost_month, cost_previous, trend_months, scope,
                               departments, by_department, small, k)

    year_revenue = [m for m in year_months if m in revenue]
    revenue_month = max((m for m in revenue if m <= last_month), default=None)
    rating_avg, rated = average_rating(active)
    goal_avg, with_goals = goal_attainment(active)
    labor_to_revenue = None
    if cost_month and cost_month in revenue and revenue[cost_month]:
        labor_to_revenue = kpis.rate(cost_acc[cost_month]["gross"], float(revenue[cost_month]))
    productivity = ProductivitySection(
        revenue_period=round(float(sum(revenue[m] for m in year_revenue)), 2) if year_revenue else None,
        revenue_per_employee=revenue_per_employee(year_months),
        previous_revenue_per_employee=revenue_per_employee(prev_year_months),
        labor_cost_to_revenue=labor_to_revenue, revenue_month=kpis.label(revenue_month) if revenue_month else None,
        worked_hours_per_day=None if small else worked_per_day(last_bucket, last_month),
        overtime_per_employee=None if small else overtime_per_employee(last_bucket, last_month),
        goal_cycle=goal_cycle, employees_with_goals=with_goals,
        goal_attainment=goal_avg if with_goals >= k else None,
        average_rating=rating_avg if rated >= k else None, rated_employees=rated,
        rating_distribution=[] if rated < k else [
            Band(label=str(r), count=sum(1 for p in active if ratings.get(p.id) == r)) for r in range(1, 6)],
        company_only=not scope.company, suppressed=small,
    )

    # ----- Monthly trend -----
    trend = []
    for i, m in enumerate(trend_months):
        first, last = kpis.bounds(m)
        index = len(ext) - n + i
        window = kpis.rolling(ext, index)
        bucket, cost = month_acc.get(m, {}), cost_acc.get(m)
        avg = timeline.average(m)
        trend.append(MonthPoint(
            month=kpis.label(m), headcount=timeline.headcount(last), hires=timeline.hired(first, last),
            exits=timeline.left(first, last), turnover_rate=timeline.turnover(window) if window else None,
            absenteeism_rate=None if small else absenteeism(bucket, m),
            overtime_per_employee=None if small else overtime_per_employee(bucket, m),
            worked_hours_per_day=None if small else worked_per_day(bucket, m),
            applications=sum(1 for f in received if (f.applied_at.year, f.applied_at.month) == m),
            recruitment_hires=sum(1 for f in hired if (f.hired_at.year, f.hired_at.month) == m),
            labor_cost=round(cost["gross"], 2) if cost and not small else None,
            labor_cost_per_employee=round(cost["gross"] / cost["paid"], 0) if cost and not small else None,
            revenue=float(revenue[m]) if m in revenue else None,
            revenue_per_employee=round(float(revenue[m]) / avg, 0) if m in revenue and avg else None,
        ))

    rows = _department_rows(scope, departments, by_department, dept_acc, dept_cost_acc, cost_month, last_month,
                            tracked, year_months, year_start, period_end, average_rating, goal_attainment,
                            report, k, targets)

    kpi_list = _kpis(scope, settings, headcount, turnover, absence, recruiting, labor, productivity, trend,
                     timeline, ext, small)
    alerts = _alerts(db, scope, targets, kpi_list, rows, headcount, position_department)

    return Dashboard(
        scope=Scope(label=scope.label, department_id=scope.department_id, manager_scope=scope.manager_scope,
                    employees=len(active), can_see_costs=scope.can_see_costs, min_group_size=k),
        period=Period(months=[kpis.label(m) for m in trend_months], start=period_start, end=period_end, as_of=today),
        targets=Targets(**targets.model_dump()),
        kpis=kpi_list, trend=trend, headcount=headcount, turnover=turnover, absence=absence,
        recruitment=recruiting, labor_cost=labor, productivity=productivity, departments=rows, alerts=alerts,
        generated_at=utcnow(),
    )


# ---------- Sections ----------

def _headcount_section(db, report, scope, active, timeline, period_start, period_end, today, small) -> HeadcountSection:
    planned = sum(d.planned for d in report.departments if d.department_id in scope.department_ids)
    vacant = sum(d.vacant for d in report.departments if d.department_id in scope.department_ids)
    hires, exits = timeline.hired(period_start, period_end), timeline.left(period_start, period_end)
    arrangements = attendance.arrangements_by_employee(db, [p.id for p in active]) if active else {}
    counts = Counter(str(a) for a in arrangements.values())
    ages = [kpis.years_between(p.birth_date, today) for p in active if p.birth_date]
    return HeadcountSection(
        current=len(active), planned=planned, vacant=vacant, vacancy_rate=kpis.rate(vacant, planned),
        hires=hires, exits=exits, net_change=hires - exits,
        average_tenure_years=kpis.mean((kpis.years_between(p.hire_date, today) for p in active), 1),
        average_age=None if small else kpis.mean(ages, 1),
        by_tenure=[Band(label=b, count=c) for b, c in
                   kpis.count_bands((kpis.years_between(p.hire_date, today) for p in active), kpis.TENURE_BANDS)],
        by_age=[] if small else [Band(label=b, count=c) for b, c in kpis.count_bands(ages, kpis.AGE_BANDS)],
        by_arrangement=[Band(label=label, count=counts.get(key, 0)) for key, label in ARRANGEMENTS.items()],
    )


def _turnover_section(people, timeline, year_months, prev_year_months, year_start, period_end) -> TurnoverSection:
    start_day = year_start - timedelta(days=1)
    at_start = [p for p in people if _employed_on(p, start_day)]
    stayed = sum(1 for p in at_start if _employed_on(p, period_end))
    leavers = [p for p in people if p.termination_date and year_start <= p.termination_date <= period_end]
    early = sum(1 for p in leavers if (p.termination_date - p.hire_date).days < 365)
    reasons = Counter((p.termination_reason or "Not recorded").strip() for p in leavers)
    return TurnoverSection(
        rate=timeline.turnover(year_months), previous_rate=timeline.turnover(prev_year_months), exits=len(leavers),
        retention_rate=kpis.rate(stayed, len(at_start)), early_exit_share=kpis.rate(early, len(leavers)),
        reasons=[Band(label=label, count=count) for label, count in kpis.top(reasons)],
    )


def _recruitment_section(settings, received, hired, prev_hired, requisitions, req_by_id) -> RecruitmentSection:
    order = [*settings.talent.pipeline_stages, "hired"]
    reached = Counter(order.index(f.furthest_stage) for f in received)
    funnel = []
    for i, stage in enumerate(order):
        count = sum(n for index, n in reached.items() if index >= i)
        funnel.append(FunnelStage(stage=STAGE_LABELS.get(stage, stage.replace("_", " ").title()), count=count,
                                  rate=kpis.rate(count, len(received))))
    open_reqs = [r for r in requisitions if r.status == "approved" and r.filled < r.seats]
    fill_days = [(f.hired_at - req_by_id[f.requisition_id].decided_at).days for f in hired
                 if f.requisition_id in req_by_id and req_by_id[f.requisition_id].decided_at]
    return RecruitmentSection(
        open_requisitions=len(open_reqs), open_seats=sum(r.seats - r.filled for r in open_reqs),
        pending_requisitions=sum(1 for r in requisitions if r.status == "pending"),
        applications=len(received), hires=len(hired),
        internal_hire_share=kpis.rate(sum(1 for f in hired if f.internal), len(hired)),
        time_to_hire_days=kpis.mean((f.hired_at - f.applied_at).days for f in hired),
        previous_time_to_hire_days=kpis.mean((f.hired_at - f.applied_at).days for f in prev_hired),
        time_to_fill_days=kpis.mean(fill_days),
        applications_per_hire=round(len(received) / len(hired), 1) if hired else None,
        average_match_score=kpis.mean(f.match_score for f in received),
        hired_match_score=kpis.mean(f.match_score for f in hired),
        funnel=funnel,
    )


def _labor_section(cost_acc, dept_cost_acc, cost_month, cost_previous, trend_months, scope, departments,
                   by_department, small, k) -> LaborCostSection:
    if small:
        return LaborCostSection(month=kpis.label(cost_month) if cost_month else None, total=None, previous_total=None,
                                per_employee=None, overtime_share=None, bonus_share=None, period_total=None,
                                by_department=[], suppressed=True)
    latest = cost_acc.get(cost_month, {})
    previous = cost_acc.get(cost_previous)
    period = [cost_acc[m]["gross"] for m in trend_months if m in cost_acc]
    names = {d.id: d.name for d in departments}
    rows = []
    for dept_id in sorted(scope.department_ids, key=lambda i: names.get(i, "")):
        bucket = dept_cost_acc.get((dept_id, cost_month))
        if not bucket:
            continue
        hidden = sum(1 for p in by_department[dept_id] if p.status == ACTIVE) < k
        rows.append(DepartmentCost(department_id=dept_id, name=names.get(dept_id, ""), suppressed=hidden,
                                   total=None if hidden else round(bucket["gross"], 2),
                                   per_employee=None if hidden else round(bucket["gross"] / bucket["paid"], 0)))
    rows.sort(key=lambda r: (r.per_employee is None, -(r.per_employee or 0)))  # ranked by the plotted value
    return LaborCostSection(
        month=kpis.label(cost_month) if cost_month else None,
        total=round(latest["gross"], 2) if latest else None,
        previous_total=round(previous["gross"], 2) if previous else None,
        per_employee=round(latest["gross"] / latest["paid"], 0) if latest else None,
        overtime_share=kpis.rate(latest["overtime"], latest["gross"]) if latest else None,
        bonus_share=kpis.rate(latest["bonuses"], latest["gross"]) if latest else None,
        period_total=round(sum(period), 2) if period else None, by_department=rows,
    )


def _department_rows(scope, departments, by_department, dept_acc, dept_cost_acc, cost_month, last_month, tracked,
                     year_months, year_start, period_end, average_rating, goal_attainment, headcount_report, k,
                     targets) -> list[DepartmentRow]:
    report = {d.department_id: d for d in headcount_report.departments}
    children = defaultdict(list)
    for d in departments:
        children[d.parent_id].append(d)
    rows = []

    def visit(parent_id, depth):
        for d in sorted(children[parent_id], key=lambda x: x.name):
            if d.id in scope.department_ids:
                row = _department_row(d, depth, scope, by_department[d.id], report.get(d.id), dept_acc.get(d.id, {}),
                                      dept_cost_acc.get((d.id, cost_month)), last_month in tracked, year_months,
                                      year_start, period_end, average_rating, goal_attainment, k, targets)
                if row.headcount or row.planned or row.exits:
                    rows.append(row)
                visit(d.id, depth + 1)
            else:
                visit(d.id, depth)

    visit(None, 0)
    return rows


def _department_row(d, depth, scope, people, report_row, absence_bucket, cost_bucket, tracked, year_months,
                    year_start, period_end, average_rating, goal_attainment, k, targets) -> DepartmentRow:
    active = [p for p in people if p.status == ACTIVE]
    hidden = len(active) < k
    timeline = kpis.Timeline(people)
    planned, vacant = (report_row.planned, report_row.vacant) if report_row else (0, 0)
    absence_rate = overtime = None
    if tracked and absence_bucket and not hidden:
        absence_rate = kpis.rate(absence_bucket["absence_leave"] + absence_bucket["unexcused"],
                                 absence_bucket["expected"], 2)
        overtime = round(absence_bucket["overtime"] / absence_bucket["people"], 1) if absence_bucket["people"] else None
    cost = None
    if cost_bucket and scope.can_see_costs and not hidden:
        cost = round(cost_bucket["gross"] / cost_bucket["paid"], 0)
    rating, rated = average_rating(active)
    goal, with_goals = goal_attainment(active)
    row = DepartmentRow(
        department_id=d.id, name=d.name, parent_id=d.parent_id, depth=depth, headcount=len(active),
        planned=planned, vacancy_rate=kpis.rate(vacant, planned), hires=timeline.hired(year_start, period_end),
        exits=timeline.left(year_start, period_end), turnover_rate=timeline.turnover(year_months),
        absenteeism_rate=absence_rate, overtime_per_employee=overtime, labor_cost_per_employee=cost,
        average_rating=None if hidden or rated < k else rating,
        goal_attainment=None if hidden or with_goals < k else goal, suppressed=hidden,
    )
    if not hidden:  # small groups are not flagged: one person's exit would look like a crisis
        checks = [("turnover", row.turnover_rate, targets.turnover_rate),
                  ("absenteeism", row.absenteeism_rate, targets.absenteeism_rate),
                  ("overtime", row.overtime_per_employee, targets.overtime_hours_per_employee),
                  ("vacancy", row.vacancy_rate, targets.vacancy_rate)]
        row.flags = [name for name, value, target in checks if kpis.status(value, target) in ("warning", "critical")]
    return row


# ---------- KPI row ----------

def _kpis(scope, settings, headcount, turnover, absence, recruiting, labor, productivity, trend, timeline, ext,
          small) -> list[Kpi]:
    targets = settings.analytics.targets
    year_ago = kpis.bounds(ext[-13])[1]
    items = [
        Kpi(key="headcount", label="Headcount", value=headcount.current, note="active employees today",
            previous=timeline.headcount(year_ago), compared_to="12 months ago",
            trend=[p.headcount for p in trend]),
        Kpi(key="turnover", label="Turnover", value=turnover.rate, unit="%", note="rolling 12 months",
            previous=turnover.previous_rate, compared_to="previous 12 months", better="down",
            target=targets.turnover_rate, status=kpis.status(turnover.rate, targets.turnover_rate),
            trend=[p.turnover_rate for p in trend]),
        Kpi(key="absenteeism", label="Absenteeism", value=absence.rate, unit="%", note=absence.month,
            previous=absence.previous_rate, compared_to="previous month", better="down",
            target=targets.absenteeism_rate, status=kpis.status(absence.rate, targets.absenteeism_rate),
            suppressed=small, trend=[p.absenteeism_rate for p in trend]),
        Kpi(key="time_to_hire", label="Time to hire", value=recruiting.time_to_hire_days, unit="days",
            note=f"{recruiting.hires} hires in the period", previous=recruiting.previous_time_to_hire_days,
            compared_to="previous period", better="down", target=targets.time_to_hire_days,
            status=kpis.status(recruiting.time_to_hire_days, targets.time_to_hire_days)),
    ]
    if labor is not None:
        items.append(Kpi(key="labor_cost", label="Labor cost", value=labor.total, unit="TRY", note=labor.month,
                         previous=labor.previous_total, compared_to="previous month", suppressed=labor.suppressed,
                         trend=[p.labor_cost for p in trend]))
    if scope.company and scope.can_see_costs:
        items.append(Kpi(key="revenue_per_employee", label="Revenue per employee",
                         value=productivity.revenue_per_employee, unit="TRY", note="last 12 months",
                         previous=productivity.previous_revenue_per_employee, compared_to="previous 12 months",
                         better="up", trend=[p.revenue_per_employee for p in trend]))
    if len(items) < 6:
        items.append(Kpi(key="overtime", label="Overtime per employee", value=productivity.overtime_per_employee,
                         unit="h", note=absence.month, better="down", target=targets.overtime_hours_per_employee,
                         status=kpis.status(productivity.overtime_per_employee, targets.overtime_hours_per_employee),
                         suppressed=small, trend=[p.overtime_per_employee for p in trend]))
    if len(items) < 6:
        items.append(Kpi(key="goal_attainment", label="Goal progress", value=productivity.goal_attainment, unit="%",
                         note=productivity.goal_cycle, better="up", suppressed=productivity.goal_attainment is None))
    return items


# ---------- Alerts (FR-ANL-08) ----------

MESSAGES = {
    "turnover": "Turnover is {value:g} % over the last 12 months (target {target:g} %)",
    "absenteeism": "Absenteeism was {value:g} % in the last month (target {target:g} %)",
    "time_to_hire": "Hiring takes {value:g} days on average (target {target:g} days)",
    "overtime": "Overtime is {value:g} h per employee in the last month (target {target:g} h)",
}
DEPARTMENT_MESSAGES = {
    "turnover": ("turnover_rate", "turnover_rate", "turnover {value:g} % (target {target:g} %)"),
    "absenteeism": ("absenteeism_rate", "absenteeism_rate", "absenteeism {value:g} % (target {target:g} %)"),
    "overtime": ("overtime_per_employee", "overtime_hours_per_employee",
                 "overtime {value:g} h per employee (target {target:g} h)"),
    "vacancy": ("vacancy_rate", "vacancy_rate", "{value:g} % of the planned seats are empty (target {target:g} %)"),
}


def _alerts(db, scope, targets, kpi_list, rows, headcount, position_department) -> list[Alert]:
    alerts = []
    for item in kpi_list:
        if item.status in ("warning", "critical") and item.key in MESSAGES and not item.suppressed:
            alerts.append(Alert(level=item.status, indicator=item.label,
                                message=MESSAGES[item.key].format(value=item.value, target=item.target)))
    if headcount.vacancy_rate is not None:
        level = kpis.status(headcount.vacancy_rate, targets.vacancy_rate)
        if level in ("warning", "critical"):
            alerts.append(Alert(level=level, indicator="Vacancies",
                                message=f"{headcount.vacant} of {headcount.planned} planned seats are empty "
                                        f"({headcount.vacancy_rate:g} %, target {targets.vacancy_rate:g} %)"))
    # Department alerts, unless the scope is one department (its alert would repeat the one above).
    # Vacancies per department stay in the table; the overall figure is enough here.
    for row in rows if len(rows) > 1 else []:
        for flag in (f for f in row.flags if f != "vacancy"):
            field, target_name, text = DEPARTMENT_MESSAGES[flag]
            value, target = getattr(row, field), getattr(targets, target_name)
            alerts.append(Alert(level=kpis.status(value, target), indicator=row.name, department_id=row.department_id,
                                message=f"{row.name}: " + text.format(value=value, target=target)))
    if scope.can_see_costs:
        at_risk = [c for c in career.succession_coverage(db)
                   if c.at_risk and position_department.get(c.position_id) in scope.department_ids]
        if at_risk:
            names = ", ".join(c.position_title for c in at_risk[:3]) + ("…" if len(at_risk) > 3 else "")
            alerts.append(Alert(level="info", indicator="Succession",
                                message=f"{len(at_risk)} critical position{'s' if len(at_risk) > 1 else ''} "
                                        f"without a successor ready now: {names}"))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(alerts, key=lambda a: (order[a.level], a.department_id is not None))


# ---------- Export (FR-ANL-08) ----------

def _cell(value) -> str:
    return "" if value is None else str(value)


def dashboard_csv(db: Session, settings: Settings, user, department_id: int | None = None,
                  months: int | None = None) -> tuple[str, str]:
    """The indicators, the monthly trend and the department table as CSV. Exports are audited."""
    data = dashboard(db, settings, user, department_id, months)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["HR dashboard", data.scope.label, "as of", data.period.as_of.isoformat()])
    writer.writerow([])
    writer.writerow(["indicator", "value", "unit", "note", "previous", "compared_to", "target", "status"])
    for k in data.kpis:
        writer.writerow([k.label, "hidden" if k.suppressed else _cell(k.value), k.unit, _cell(k.note),
                         _cell(k.previous), _cell(k.compared_to), _cell(k.target), _cell(k.status)])
    writer.writerow([])
    columns = ["month", "headcount", "hires", "exits", "turnover_rate", "absenteeism_rate",
               "overtime_per_employee", "worked_hours_per_day", "applications", "recruitment_hires"]
    if data.scope.can_see_costs:
        columns += ["labor_cost", "labor_cost_per_employee", "revenue", "revenue_per_employee"]
    writer.writerow(columns)
    for point in data.trend:
        writer.writerow([_cell(getattr(point, c)) for c in columns])
    writer.writerow([])
    columns = ["name", "headcount", "planned", "vacancy_rate", "hires", "exits", "turnover_rate", "absenteeism_rate",
               "overtime_per_employee", "labor_cost_per_employee", "average_rating", "goal_attainment"]
    writer.writerow(["department", *columns[1:]])
    for row in data.departments:
        writer.writerow([_cell(getattr(row, c)) for c in columns])
    audit.record(db, "analytics.dashboard_exported", user, "department" if department_id else None, department_id,
                 data.scope.label)
    db.commit()
    return f"hr-dashboard-{data.period.as_of.isoformat()}.csv", out.getvalue()
