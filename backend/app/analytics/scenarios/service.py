"""Scenario analysis & decision support (feature 3.2.5, FR-ANL-27…32).

Scenarios (FR-ANL-27) are stored proposals: changes on top of a workforce plan, prepared by HR or an
executive, submitted for a decision and accepted or rejected by an executive (AD-25). An accepted scenario
can become a draft workforce plan, so the forecast (3.2.2) follows the decision.

The impact (FR-ANL-28…31) is never stored (AD-15, AD-24). On every request the service measures the
history once through the workforce forecast (``planning.measure``), then projects the baseline and the
scenario with the pure functions of ``simulation.py``:

    measure (planning) → departments as units → changes as levers → first projection
        → behavioural effects (attrition model, 3.2.3) → final projection → skills (3.2.4)
        → each change alone, sensitivity → aggregate, protect small groups → decision support

Who sees what (AD-17, NFR-PRV-08, NFR-PRV-11): only HR and executives use it, and it shows only
aggregates. Pay adjustments and model effects are computed per person but leave the service only as sums
of groups; figures of departments under ``min_group_size`` are hidden. The system recommends nothing about a
named person: an executive decides on the whole proposal (human oversight).
"""

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.analytics.attrition import features as ft
from app.analytics.attrition import service as attrition
from app.analytics.dashboard import kpis
from app.analytics.dashboard.schemas import Alert, Kpi
from app.analytics.planning import forecast as fc
from app.analytics.planning import service as planning
from app.analytics.planning.schemas import PlanIn
from app.analytics.scenarios import repository as repo
from app.analytics.scenarios import simulation as sim
from app.analytics.scenarios.models import Scenario, ScenarioChange, ScenarioStatus
from app.analytics.scenarios.schemas import (
    Basis,
    ChangeImpact,
    ChangeIn,
    ChangeOut,
    Comparison,
    ComparisonRow,
    CompetencyImpact,
    CostLine,
    DecisionIn,
    DepartmentImpact,
    Impact,
    Method,
    ScenarioIn,
    ScenarioMonth,
    ScenarioOut,
    Sensitivity,
    SimulationResult,
    SkillsImpact,
)
from app.analytics.skills import service as skills
from app.config import Settings
from app.core_hr.organization import service as organization
from app.core_hr.payroll import service as payroll
from app.database import utcnow
from app.errors import Conflict, NotFound, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.talent.competencies import service as competencies

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DAYS_A_MONTH = 30.44
HEADCOUNT_KINDS = {"hire", "reduce", "freeze", "transfer"}
MODEL_KINDS = {"raise", "pay_equity", "hire", "reduce", "freeze", "transfer"}
COST_LABELS = {"labor": "Pay (recurring)", "overtime": "Overtime pay change", "hiring": "Hiring",
               "severance": "Severance", "bonus": "Bonuses", "training": "Trainings", "programme": "Retention programmes"}


def _month_text(label: str) -> str:
    year, month = label.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def _money(value: float | None) -> str:
    if value is None:
        return "—"
    a = abs(value)
    sign = "−" if value < 0 else ""
    if a >= 1e6:
        return f"{sign}₺{a / 1e6:.1f}M"
    if a >= 1e4:
        return f"{sign}₺{a / 1e3:.0f}K"
    return f"{sign}₺{a:,.0f}"


def _people(n: float) -> str:
    n = round(n)
    return f"{n} {'person' if n == 1 else 'people'}"


def _employed_today(record, day: date) -> bool:
    return record.hire_date <= day and (record.termination_date is None or record.termination_date > day)


# ====================================================================================
# Scenarios (FR-ANL-27)
# ====================================================================================

@dataclass
class _Names:
    departments: dict[int, str]
    positions: dict[int, object]
    competencies: dict[int, str]
    plans: dict[int, str]
    approved: tuple[int, str] | None


def _names(db: Session) -> _Names:
    plans = planning.list_plans(db)
    approved = next(((p.id, p.name) for p in plans if p.status == "approved"), None)
    return _Names(departments={d.id: d.name for d in organization.list_departments(db)},
                  positions={p.id: p for p in organization.list_positions(db)},
                  competencies={c: x.name for c, x in competencies.names(db).items()},
                  plans={p.id: p.name for p in plans}, approved=approved)


def _label(c, names: _Names) -> str:
    """A change in words."""
    dep = names.departments.get(c.department_id) if c.department_id else None
    where = f" in {dep}" if dep else " company-wide"
    start = _month_text(c.start_month)
    if c.kind == "hire":
        role = names.positions[c.position_id].title if c.position_id in names.positions else None
        what = f"Hire {c.people} × {role}" if role else f"Hire {_people(c.people or 0)}"
        pay = f" at {_money(c.amount)} a month" if c.amount else ""
        return f"{what}{where} from {start}{pay}"
    if c.kind == "reduce":
        how = "through layoffs" if c.mode == "layoff" else "by not replacing leavers"
        return f"Reduce {dep or 'the company'} by {_people(c.people or 0)} from {start} {how}"
    if c.kind == "freeze":
        until = f" – {_month_text(c.end_month)}" if c.end_month else " to the horizon end"
        return f"Hiring freeze{where}, {start}{until}"
    if c.kind == "transfer":
        target = names.departments.get(c.target_department_id, "?")
        if c.people:
            return f"Move {_people(c.people)} and their work from {dep} to {target} in {start}"
        return f"Merge {dep} into {target} in {start}"
    if c.kind == "raise":
        return f"Pay raise of {c.percent:g} %{where} from {start}"
    if c.kind == "pay_equity":
        return f"Lift pay to at most {c.percent:g} % below the position median{where} from {start}"
    if c.kind == "bonus":
        size = _money(c.amount) + " a person" if c.amount else f"{c.percent:g} % of monthly pay"
        return f"One-off bonus of {size}{where} in {start}"
    if c.kind == "retention":
        until = f" – {_month_text(c.end_month)}" if c.end_month else ""
        cost = f", {_money(c.amount)} a month" if c.amount else ""
        return f"Retention programme{where}: attrition {c.percent:+g} % from {start}{until}{cost}"
    if c.kind == "training":
        competency = names.competencies.get(c.competency_id, "?")
        most = f"up to {_people(c.people)}" if c.people else "everyone who needs it"
        return f"Train {most}{where} in {competency} to level {c.level} in {start}"
    return c.kind


def _change_out(c, names: _Names) -> ChangeOut:
    data = {k: getattr(c, k) for k in ChangeIn.model_fields}
    return ChangeOut(**data, id=getattr(c, "id", None), label=_label(c, names),
                     department_name=names.departments.get(c.department_id),
                     target_department_name=names.departments.get(c.target_department_id),
                     position_title=names.positions[c.position_id].title if c.position_id in names.positions else None,
                     competency_name=names.competencies.get(c.competency_id))


def _out(s: Scenario, names: _Names, user) -> ScenarioOut:
    plan_name = names.plans.get(s.plan_id) if s.plan_id else (names.approved[1] if names.approved else None)
    data = {k: getattr(s, k) for k in ("id", "name", "description", "status", "plan_id", "horizon_months",
                                       "revenue_growth_pct", "salary_increase_pct", "created_by_name", "created_at",
                                       "updated_at", "submitted_by_name", "submitted_at", "decided_by_name",
                                       "decided_at", "decision_note", "result_plan_id")}
    return ScenarioOut(**data, plan_name=plan_name, changes=[_change_out(c, names) for c in s.changes],
                       result_plan_name=names.plans.get(s.result_plan_id) if s.result_plan_id else None,
                       can_edit=s.status == ScenarioStatus.DRAFT,
                       can_decide=s.status == ScenarioStatus.SUBMITTED and user.has_any_role(Role.EXECUTIVE))


def _get(db: Session, scenario_id: int) -> Scenario:
    s = repo.get(db, scenario_id)
    if s is None:
        raise NotFound("Scenario not found")
    return s


def list_scenarios(db: Session, user) -> list[ScenarioOut]:
    names = _names(db)
    return [_out(s, names, user) for s in repo.list_all(db)]


def get_scenario(db: Session, user, scenario_id: int) -> ScenarioOut:
    return _out(_get(db, scenario_id), _names(db), user)


def _check(db: Session, settings: Settings, data: ScenarioIn, names: _Names) -> list[ChangeIn]:
    """Validate the changes; returns them with derived fields filled in (e.g. the department of a role)."""
    if len(data.changes) > settings.analytics.scenarios.max_changes:
        raise ValidationFailed(f"A scenario has at most {settings.analytics.scenarios.max_changes} changes")
    if data.plan_id is not None and data.plan_id not in names.plans:
        raise NotFound("Workforce plan not found")
    out = []
    for i, c in enumerate(data.changes, start=1):
        def fail(message: str):
            raise ValidationFailed(f"Change {i} ({c.kind}): {message}")
        c = c.model_copy()
        for dep in (c.department_id, c.target_department_id):
            if dep is not None and dep not in names.departments:
                raise NotFound("Department not found")
        if c.end_month and c.end_month < c.start_month:
            fail("the end month is before the start month")
        if c.kind == "hire":
            if c.position_id is not None:
                if c.position_id not in names.positions:
                    raise NotFound("Position not found")
                own = names.positions[c.position_id].department_id
                if c.department_id not in (None, own):
                    fail("the role belongs to another department")
                c.department_id = own
            if c.department_id is None or not c.people:
                fail("give a department or a role and the number of people")
        elif c.kind == "reduce":
            if c.department_id is None or not c.people:
                fail("give a department and the number of people")
            c.mode = c.mode or "attrition"
        elif c.kind == "transfer":
            if c.department_id is None or c.target_department_id is None:
                fail("give the department people leave and the one they join")
            if c.department_id == c.target_department_id:
                fail("people must move to another department")
        elif c.kind == "raise":
            if not c.percent or c.percent <= 0:
                fail("give the raise in percent")
        elif c.kind == "pay_equity":
            if c.percent is None or not 0 <= c.percent <= 50:
                fail("give the floor below the position's median, 0–50 %")
        elif c.kind == "bonus":
            if not c.amount and not (c.percent and c.percent > 0):
                fail("give an amount per person or a percent of monthly pay")
        elif c.kind == "retention":
            if not c.percent:
                fail("give the change of attrition in percent, e.g. −20")
        elif c.kind == "training":
            if c.competency_id is None or c.level is None:
                fail("give a competency and the level people reach")
            if c.competency_id not in names.competencies:
                raise NotFound("Competency not found")
        out.append(c)
    return out


def _apply(db: Session, settings: Settings, s: Scenario, data: ScenarioIn) -> None:
    other = repo.find_by_name(db, data.name)
    if other is not None and other.id != s.id:
        raise Conflict(f"There is already a scenario called '{data.name}'")
    changes = _check(db, settings, data, _names(db))
    for column in ("name", "description", "plan_id", "horizon_months", "revenue_growth_pct", "salary_increase_pct"):
        setattr(s, column, getattr(data, column))
    s.changes.clear()
    db.flush()
    s.changes.extend(ScenarioChange(position=i, **c.model_dump()) for i, c in enumerate(changes))


def create_scenario(db: Session, settings: Settings, user, data: ScenarioIn) -> ScenarioOut:
    s = Scenario(status=ScenarioStatus.DRAFT, created_by_id=user.id, created_by_name=user.full_name)
    _apply(db, settings, s, data)
    repo.add(db, s)
    audit.record(db, "scenario.created", user, "scenario", s.id, f"{s.name}: {len(s.changes)} changes")
    db.commit()
    return get_scenario(db, user, s.id)


def update_scenario(db: Session, settings: Settings, user, scenario_id: int, data: ScenarioIn) -> ScenarioOut:
    s = _get(db, scenario_id)
    if s.status != ScenarioStatus.DRAFT:
        raise Conflict("Only a draft can be changed; copy the scenario to change it")
    _apply(db, settings, s, data)
    audit.record(db, "scenario.updated", user, "scenario", s.id, f"{s.name}: {len(s.changes)} changes")
    db.commit()
    return get_scenario(db, user, s.id)


def _as_input(s: Scenario, name: str | None = None) -> ScenarioIn:
    return ScenarioIn(name=name or s.name, description=s.description, plan_id=s.plan_id,
                      horizon_months=s.horizon_months, revenue_growth_pct=s.revenue_growth_pct,
                      salary_increase_pct=s.salary_increase_pct,
                      changes=[ChangeIn(**{k: getattr(c, k) for k in ChangeIn.model_fields}) for c in s.changes])


def copy_scenario(db: Session, settings: Settings, user, scenario_id: int) -> ScenarioOut:
    source = _get(db, scenario_id)
    name, n = f"{source.name} (copy)", 2
    while repo.find_by_name(db, name):
        name, n = f"{source.name} (copy {n})", n + 1
    return create_scenario(db, settings, user, _as_input(source, name[:120]))


def delete_scenario(db: Session, user, scenario_id: int) -> None:
    s = _get(db, scenario_id)
    if s.status in (ScenarioStatus.SUBMITTED, ScenarioStatus.ACCEPTED):
        raise Conflict("A submitted or accepted scenario is kept as the record of the decision")
    audit.record(db, "scenario.deleted", user, "scenario", s.id, s.name)
    repo.delete(db, s)
    db.commit()


def submit(db: Session, user, scenario_id: int) -> ScenarioOut:
    """HR or an executive asks the executives to decide; the scenario is locked from now on."""
    s = _get(db, scenario_id)
    if s.status != ScenarioStatus.DRAFT:
        raise Conflict("Only a draft can be submitted")
    if not s.changes and s.revenue_growth_pct is None and s.salary_increase_pct is None:
        raise ValidationFailed("Add at least one change before asking for a decision")
    s.status, s.submitted_at, s.submitted_by_name = ScenarioStatus.SUBMITTED, utcnow(), user.full_name
    audit.record(db, "scenario.submitted", user, "scenario", s.id, s.name)
    bus.publish("scenario.submitted", db=db, actor=user, scenario_id=s.id, scenario_name=s.name,
                submitted_by=user.full_name, submitter_user_id=user.id)
    db.commit()
    return get_scenario(db, user, s.id)


def decide(db: Session, user, scenario_id: int, data: DecisionIn) -> ScenarioOut:
    """An executive accepts or rejects a submitted scenario (the reason is required for a rejection)."""
    s = _get(db, scenario_id)
    if s.status != ScenarioStatus.SUBMITTED:
        raise Conflict("Only a submitted scenario can be decided")
    if not data.accept and not data.note:
        raise ValidationFailed("Give the reason for the rejection")
    s.status = ScenarioStatus.ACCEPTED if data.accept else ScenarioStatus.REJECTED
    s.decided_at, s.decided_by_name, s.decision_note = utcnow(), user.full_name, data.note
    audit.record(db, f"scenario.{s.status}", user, "scenario", s.id, f"{s.name}: {data.note or ''}".strip(": "))
    bus.publish("scenario.decided", db=db, actor=user, scenario_id=s.id, scenario_name=s.name,
                accepted=data.accept, decided_by=user.full_name, note=data.note, decider_user_id=user.id,
                creator_user_id=s.created_by_id)
    db.commit()
    return get_scenario(db, user, s.id)


def to_plan(db: Session, settings: Settings, user, scenario_id: int) -> ScenarioOut:
    """An accepted scenario becomes a draft workforce plan: the objectives with the scenario's overrides, and
    the headcount the scenario reaches as the target of every department whose headcount it changes."""
    s = _get(db, scenario_id)
    if s.status != ScenarioStatus.ACCEPTED:
        raise Conflict("Only an accepted scenario becomes a workforce plan")
    if s.result_plan_id and s.result_plan_id in _names(db).plans:
        raise Conflict("A workforce plan was already created from this scenario")
    ctx = _Context(db, settings)
    spec = _as_input(s)
    result = ctx.project(spec)
    base_plan = result.measured.plan
    objectives = result.measured.objectives
    targets = {t.department_id: t.headcount for t in (base_plan.targets if base_plan else [])}
    for unit_id in result.headcount_units:
        targets[unit_id] = max(round(result.final.units[unit_id].headcount[-1]), 0)
    name, n = f"{s.name} (plan)"[:120], 2
    taken = set(_names(db).plans.values())
    while name.lower() in {x.lower() for x in taken}:
        name, n = f"{s.name} (plan {n})"[:120], n + 1
    note = (f"From the scenario \"{s.name}\", accepted by {s.decided_by_name} on {s.decided_at:%d %b %Y}."
            + (f" {s.description}" if s.description else ""))[:500]
    plan = planning.create_plan(db, user, PlanIn(
        name=name, horizon_months=s.horizon_months,
        revenue_growth_pct=s.revenue_growth_pct if s.revenue_growth_pct is not None else objectives.revenue_growth_pct,
        productivity_change_pct=objectives.productivity_change_pct,
        salary_increase_pct=s.salary_increase_pct if s.salary_increase_pct is not None else objectives.salary_increase_pct,
        salary_increase_month=objectives.salary_increase_month, note=note,
        targets=[{"department_id": d, "headcount": n} for d, n in sorted(targets.items())]))
    s = _get(db, scenario_id)
    s.result_plan_id = plan.id
    audit.record(db, "scenario.plan_created", user, "scenario", s.id, f"{s.name} → {plan.name}")
    db.commit()
    return get_scenario(db, user, s.id)


# ====================================================================================
# Simulation (FR-ANL-28…31)
# ====================================================================================

@dataclass
class _Projection:
    measured: object
    units: list[sim.Unit]
    world_base: sim.World
    world: sim.World
    levers: list[sim.Lever]
    changes: list[ChangeIn]
    baseline: sim.Outcome
    final: sim.Outcome
    model_effects: dict[int, float]          # department → change of voluntary risk (factor)
    affected: list[int | None]               # people directly affected by each change
    headcount_units: set[int]
    skills_trainings: list
    skills_hires: list
    notes: list[list[str]] = field(default_factory=list)


class _Context:
    """Data gathered once per request and shared by every projection (the baseline, the scenario, each
    change alone, the sensitivity runs, the scenarios of a comparison)."""

    def __init__(self, db: Session, settings: Settings):
        self.db, self.settings = db, settings
        self.cfg = settings.analytics.scenarios
        self._measured: dict = {}
        self._model = None
        self._model_loaded = False
        self._pay = None
        self._skills: dict = {}
        self.departments = organization.list_departments(db)
        self.positions = {p.id: p for p in organization.list_positions(db)}

    # ----- Lazy inputs -----
    def measured(self, plan_id: int | None, horizon: int):
        key = (plan_id, horizon)
        if key not in self._measured:
            self._measured[key] = planning.measure(self.db, self.settings, planning.choose_plan(self.db, plan_id),
                                                   horizon)
        return self._measured[key]

    def model(self):
        if not self._model_loaded:
            self._model, self._model_loaded = attrition.model_view(self.db), True
        return self._model

    def pay(self, ms) -> dict[int, tuple[float, float]]:
        """{employee: (monthly base pay, pay ÷ median of the position)} of the latest approved payroll month,
        for people employed today who are not leaving. Used for sums only."""
        if self._pay is None:
            self._pay = {}
            if ms.paid_months:
                month = ms.paid_months[-1]
                live = {r.id: r for r in ms.records if _employed_today(r, ms.today) and not r.termination_date}
                rows = [(c.employee_id, (c.year, c.month),
                         float(c.gross) - float(c.overtime_pay) - float(c.bonuses) - float(c.benefits))
                        for c in payroll.approved_costs(self.db, month, month) if c.employee_id in live]
                ratios = ft.peer_ratios(rows, {e: r.position_id for e, r in live.items()},
                                        {e: r.department_id for e, r in live.items()})
                self._pay = {e: (base, ratios[e][month]) for e, _m, base in rows if e in ratios}
        return self._pay

    def skills(self, trainings: list, hires: list) -> skills.WhatIfSkills:
        key = repr((trainings, hires))
        if key not in self._skills:
            self._skills[key] = skills.what_if(self.db, self.settings, trainings, hires)
        return self._skills[key]

    # ----- Building blocks -----
    def worlds(self, ms, spec: ScenarioIn) -> tuple[sim.World, sim.World]:
        o = ms.objectives
        known = [m for m in ms.history if m in ms.revenue]
        heads = sum(ms.company_timeline.average(m) for m in known)
        per_employee = sum(ms.revenue[m] for m in known) / heads if heads else None
        all_ids = {d.id for d in ms.departments}
        _hire_days, lead = ms.lead_time(all_ids)
        fte = ms.fte_hours or self.settings.working_time.standard_hours_per_day * 21.7
        base = sim.World(
            future=ms.future, history_length=len(ms.history), revenue_growth_pct=o.revenue_growth_pct,
            productivity_change_pct=o.productivity_change_pct, salary_increase_pct=o.salary_increase_pct,
            salary_increase_month=o.salary_increase_month,
            revenue=fc.revenue_forecast(ms.revenue, ms.history, ms.future, o.revenue_growth_pct),
            revenue_per_employee=per_employee, fte_hours=fte,
            voluntary_share=ms.voluntary_share(set(self.settings.analytics.attrition.involuntary_reasons)),
            lead_months=lead / DAYS_A_MONTH, overtime_multiplier=self.settings.payroll.overtime_multiplier,
            hiring_cost_months=self.cfg.hiring_cost_months, severance_months=self.cfg.severance_months,
            absorption=self.cfg.overtime_absorption, unfilled_share=self.cfg.unfilled_revenue_share)
        growth = spec.revenue_growth_pct if spec.revenue_growth_pct is not None else o.revenue_growth_pct
        raise_pct = spec.salary_increase_pct if spec.salary_increase_pct is not None else o.salary_increase_pct
        scenario = replace(base, revenue_growth_pct=growth, salary_increase_pct=raise_pct,
                           revenue=fc.revenue_forecast(ms.revenue, ms.history, ms.future, growth))
        return base, scenario

    def units(self, ms) -> list[sim.Unit]:
        months = len(ms.recent) or 1
        fallback = ms.company_base or 0.0
        return [sim.Unit(id=d.id, current=d.current, rate=d.rate, joining=list(d.joining), leaving=list(d.leaving),
                         average=d.average, target=d.target, base_cost=d.base_cost or fallback, bonus=dict(d.bonus),
                         overtime=ms.overtime.get(d.id, 0.0) / months, planned_seats=ms.planned_seats.get(d.id, 0))
                for d in ms.depts.values()]

    def scope(self, department_id: int | None, unit_ids: set[int]) -> list[int]:
        if department_id is None:
            return sorted(unit_ids)
        return sorted(kpis.subtree(self.departments, department_id) & unit_ids)

    def levers(self, ms, changes: list[ChangeIn], unit_ids: set[int]) -> tuple[list[sim.Lever], list[int | None]]:
        future = ms.future
        out, affected = [], []
        pay = None
        for c in changes:
            t0 = sim.month_index(future, c.start_month)
            t1 = sim.month_index(future, c.end_month) + 1 if c.end_month else None
            own = [c.department_id] if c.department_id in unit_ids else []
            people = None
            if c.kind in ("hire", "reduce"):
                lever = sim.Lever(c.kind, own, t0, t1, people=c.people, amount=c.amount, mode=c.mode)
                people = c.people
            elif c.kind == "transfer":
                lever = sim.Lever(c.kind, own, t0, people=c.people, target=c.target_department_id)
                people = c.people or (ms.depts[c.department_id].current if c.department_id in ms.depts else 0)
            elif c.kind == "pay_equity":
                pay = pay if pay is not None else self.pay(ms)
                members = set(self.scope(c.department_id, unit_ids))
                floor = 1 - c.percent / 100
                lift: dict[int, float] = defaultdict(float)
                live = {r.id: r.department_id for r in ms.records if r.id in pay}
                count = 0
                for e, (base, ratio) in pay.items():
                    if live.get(e) in members and ratio < floor:
                        lift[live[e]] += base * (floor / ratio - 1)
                        count += 1
                lever = sim.Lever(c.kind, sorted(members), t0, t1, percent=c.percent, lift=dict(lift))
                people = count
            else:
                members = self.scope(c.department_id, unit_ids)
                amount = c.amount
                if c.kind == "training" and amount is None:
                    amount = self.cfg.training_cost_per_person
                lever = sim.Lever(c.kind, members, t0, t1, people=c.people, percent=c.percent, amount=amount)
                if c.kind in ("raise", "bonus", "retention", "freeze"):
                    people = sum(ms.depts[u].current for u in members if u in ms.depts)
            out.append(lever)
            affected.append(people)
        return out, affected

    def effects(self, ms, units: list[sim.Unit], world: sim.World, levers: list[sim.Lever], baseline: sim.Outcome,
                strength: float = 1.0) -> tuple[dict[int, tuple[int, float]], dict[int, float]]:
        """Behavioural effects of the attrition model: {department: (first month, factor on its exit rate)}
        and {department: factor on its voluntary risk}."""
        view = self.model()
        if view is None or not levers:
            return {}, {}
        first = sim.run(units, world, levers, None, baseline)
        starts: dict[int, int] = {}
        for lever in levers:
            if lever.kind in HEADCOUNT_KINDS:
                for u in [*lever.units, *([lever.target] if lever.target else [])]:
                    starts[u] = min(starts.get(u, lever.t0), lever.t0)
        shifts = sim.overtime_shift(units, baseline, first, starts, world)
        raised: dict[int, int] = {}
        for lever in levers:
            if lever.kind == "raise" and (lever.percent or 0) > 0 and lever.t0 < len(world.future):
                for u in lever.units:
                    raised[u] = min(raised.get(u, lever.t0), lever.t0)
        equity = [lv for lv in levers if lv.kind == "pay_equity" and lv.t0 < len(world.future)]
        pay = self.pay(ms) if equity else {}
        department = {r.id: r.department_id for r in ms.records}
        rows_of: dict[int, list] = defaultdict(list)
        for e, (dep, values) in view.people.items():
            rows_of[department.get(e, dep)].append((e, values))
        i_ot, i_pay, i_prog = ft.KEYS.index("overtime_hours"), ft.KEYS.index("pay_vs_peers"), \
            ft.KEYS.index("years_since_progress")
        out, factors = {}, {}
        for u in units:
            shift, raise_from = shifts.get(u.id), raised.get(u.id)
            floors = [(lv.t0, 100 * (1 - (lv.percent or 0) / 100)) for lv in equity if u.id in lv.units]
            if shift is None and raise_from is None and not floors or not rows_of.get(u.id):
                continue
            floor = max((f for _t, f in floors), default=None)

            def adjust(e: int, values: list) -> list:
                v = list(values)
                if shift is not None and v[i_ot] is not None:
                    v[i_ot] = max(v[i_ot] + shift, 0.0)
                lifted = floor is not None and e in pay and pay[e][1] < floor / 100
                if lifted:
                    v[i_pay] = max(v[i_pay] if v[i_pay] is not None else -100.0, floor - 100)
                if raise_from is not None or lifted:
                    v[i_prog] = 0.0
                return v

            factor = sim.group_factor(view.risk, rows_of[u.id], adjust)
            if factor is None or abs(factor - 1) < 0.005:
                continue
            start = min([s for s in (starts.get(u.id) if shift is not None else None, raise_from,
                                     *[t for t, _f in floors]) if s is not None])
            factors[u.id] = factor
            out[u.id] = (start, sim.rate_factor(factor, world.voluntary_share, strength))
        return out, factors

    # ----- One projection -----
    def project(self, spec: ScenarioIn, only: int | None = None, world_change=None, strength: float = 1.0,
                with_skills: bool = True) -> _Projection:
        """The baseline and the scenario ``spec`` (only its change number ``only`` when given)."""
        ms = self.measured(spec.plan_id, spec.horizon_months)
        units = self.units(ms)
        unit_ids = {u.id for u in units}
        world_base, world = self.worlds(ms, spec)
        changes = list(spec.changes)
        if only is not None:
            changes = [changes[only]] if only >= 0 else []
            world = world_base if only >= 0 else world  # -1: only the overrides of the objectives
        if world_change:
            world_base, world = world_change(world_base), world_change(world)
        levers, affected = self.levers(ms, changes, unit_ids)
        baseline = sim.run(units, world_base, [], None, None)
        effects, factors = self.effects(ms, units, world, levers, baseline, strength)
        final = sim.run(units, world, levers, effects, baseline)
        headcount_units = {u for lv, c in zip(levers, changes) if c.kind in HEADCOUNT_KINDS
                           for u in [*lv.units, *([lv.target] if lv.target else [])]}
        trainings = [(None if c.department_id is None else set(self.scope(c.department_id, unit_ids)),
                      c.competency_id, c.level, c.people) for c in changes if c.kind == "training"]
        hires = [(c.position_id, c.people) for c in changes if c.kind == "hire" and c.position_id and c.people]
        return _Projection(ms, units, world_base, world, levers, changes, baseline, final,
                           {u: f for u, f in factors.items()}, affected, headcount_units, trainings, hires)


def _training_people(ctx: _Context, p: _Projection) -> list[sim.Lever]:
    """Fill in the participants of the trainings (the people who need the competency), so they are costed."""
    if not p.skills_trainings:
        return p.levers
    result = ctx.skills(p.skills_trainings, [])
    counts = iter(result.trained)
    for lever, c in zip(p.levers, p.changes):
        if c.kind == "training":
            lever.people = next(counts)
    return p.levers


def _projected(ctx: _Context, spec: ScenarioIn, **kwargs) -> _Projection:
    """A projection whose training levers know their participants (a second run when there are trainings)."""
    p = ctx.project(spec, **kwargs)
    if p.skills_trainings:
        levers = _training_people(ctx, p)
        p.final = sim.run(p.units, p.world, levers,
                          ctx.effects(p.measured, p.units, p.world, levers, p.baseline, kwargs.get("strength", 1.0))[0],
                          p.baseline)
        for i, (lever, c) in enumerate(zip(p.levers, p.changes)):
            if c.kind == "training":
                p.affected[i] = int(lever.people or 0)
    return p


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


def _overtime_per_person(path: sim.Path, t: int) -> float | None:
    return round(path.overtime[t] / path.headcount[t], 1) if path.headcount[t] > 0 else None


def _annual(exits: list[float], headcount: list[float], start: float) -> float | None:
    """Exits a year in percent of the average headcount."""
    average = (start + sum(headcount)) / (len(headcount) + 1) if headcount else 0
    return round(100 * sum(exits) / average * 12 / len(exits), 1) if average and exits else None


def simulate(db: Session, settings: Settings, user, spec: ScenarioIn, scenario: Scenario | None = None) -> SimulationResult:
    """The impact of a scenario against the baseline (its plan without changes)."""
    names = _names(db)
    changes = _check(db, settings, spec, names)
    spec = spec.model_copy(update={"changes": changes})
    ctx = _Context(db, settings)
    return _result(ctx, spec, names, scenario)


def simulate_saved(db: Session, settings: Settings, user, scenario_id: int) -> SimulationResult:
    s = _get(db, scenario_id)
    return simulate(db, settings, user, _as_input(s), s)


def _result(ctx: _Context, spec: ScenarioIn, names: _Names, scenario: Scenario | None) -> SimulationResult:
    cfg = ctx.cfg
    settings = ctx.settings
    k_min = settings.analytics.min_group_size
    p = _projected(ctx, spec)
    ms, base, final, world = p.measured, p.baseline, p.final, p.world
    h = len(ms.future)
    labels = [kpis.label(m) for m in ms.future]
    current = sum(u.current for u in p.units)
    by_id = {u.id: u for u in p.units}
    view = ctx.model()

    # ----- Skills (3.2.4) -----
    skills_impact = None
    if p.skills_trainings or p.skills_hires:
        w = ctx.skills(p.skills_trainings, p.skills_hires)
        hidden = w.hidden
        skills_impact = SkillsImpact(
            assessed=w.assessed, suppressed=hidden,
            readiness_before=None if hidden else w.readiness_before, readiness_after=None if hidden else w.readiness_after,
            gap_people_before=None if hidden else w.gap_people_before,
            gap_people_after=None if hidden else w.gap_people_after,
            short_before=[] if hidden else w.short_before, short_after=[] if hidden else w.short_after,
            competencies=[] if hidden else [CompetencyImpact(**vars(c)) for c in w.competencies[:8]
                                            if c.needed_before >= k_min],
            trained=sum(w.trained))

    # ----- Totals -----
    def total_cost(o: sim.Outcome) -> float:
        return sum(o.total.cost())

    base_cost, scen_cost = total_cost(base), total_cost(final)
    base_one, scen_one = base.total.one_off_total(), final.total.one_off_total()
    base_risk, scen_risk = sum(base.revenue_at_risk), sum(final.revenue_at_risk)
    net = final.net_against(base)
    base_exits, scen_exits = sum(base.total.exits), sum(final.total.exits)
    revenue = [r for r in world.revenue]
    known_revenue = None not in revenue and bool(revenue)
    share_b = kpis.rate(base_cost, sum(p.world_base.revenue)) if None not in p.world_base.revenue else None
    share_s = kpis.rate(scen_cost, sum(revenue)) if known_revenue else None
    ot_b, ot_s = _overtime_per_person(base.total, h - 1), _overtime_per_person(final.total, h - 1)
    has_costs = ms.company_base is not None
    scale = base_cost + base_one + base_risk
    verdict = "neutral" if abs(net) < 0.0002 * max(scale, 1) else "better" if net > 0 else "worse"
    avoided = base_exits - scen_exits
    per_exit = round(-net / avoided, 0) if avoided >= 0.5 and net < 0 else None  # net of what fewer exits save
    impact = Impact(
        net=round(net, 0), verdict=verdict, labor_cost=round(scen_cost - base_cost, 0),
        one_off=round(scen_one - base_one, 0), revenue_at_risk=round(scen_risk - base_risk, 0),
        headcount_end=round(final.total.headcount[-1] - base.total.headcount[-1], 1),
        exits=round(scen_exits - base_exits, 1), exits_avoided=round(avoided, 1),
        overtime_per_person=round(ot_s - ot_b, 1) if ot_s is not None and ot_b is not None else None,
        cost_per_avoided_exit=per_exit,
        summary=_summary(h, net, scen_cost - base_cost, scen_one - base_one, scen_risk - base_risk, avoided,
                         ot_s - ot_b if ot_s is not None and ot_b is not None else None,
                         final.total.headcount[-1] - base.total.headcount[-1]))

    # ----- KPI row: the scenario against the baseline -----
    end = labels[-1]
    kpi_list = [
        Kpi(key="headcount", label="Headcount", value=round(final.total.headcount[-1]), note=end,
            previous=round(base.total.headcount[-1]), compared_to="the plan",
            trend=[round(x, 1) for x in final.total.headcount]),
        Kpi(key="labor_cost", label=f"Labor cost, {h} months", unit="TRY", value=round(scen_cost, 0),
            previous=round(base_cost, 0), compared_to="the plan", better="down", note="pay and overtime",
            trend=[round(x, 0) for x in final.total.cost()]),
        Kpi(key="one_off", label="One-off costs", unit="TRY", value=round(scen_one, 0), previous=round(base_one, 0),
            compared_to="the plan", better="down", note="hiring, severance, bonuses, trainings",
            trend=[round(sum(final.total.one_off[k][t] for k in sim.ONE_OFFS), 0) for t in range(h)]),
        Kpi(key="exits", label="Expected exits", value=round(scen_exits, 1), previous=round(base_exits, 1),
            compared_to="the plan", better="down", note=f"over {h} months",
            trend=[round(x, 2) for x in final.total.exits]),
        Kpi(key="revenue_at_risk", label="Revenue at risk", unit="TRY", value=round(scen_risk, 0),
            previous=round(base_risk, 0), compared_to="the plan", better="down", note="unfilled work and vacancies",
            trend=[round(x, 0) for x in final.revenue_at_risk]),
        Kpi(key="overtime", label="Overtime per person", unit="h", value=ot_s, previous=ot_b, compared_to="the plan",
            better="down", note=f"a month, {_month_text(end)}",
            target=settings.analytics.targets.overtime_hours_per_employee,
            trend=[_overtime_per_person(final.total, t) for t in range(h)]),
    ]
    if share_s is not None:
        kpi_list.insert(3, Kpi(key="cost_share", label="Labor cost ÷ revenue", unit="%", value=share_s,
                               previous=share_b, compared_to="the plan", better="down", note=f"next {h} months"))
    if skills_impact and not skills_impact.suppressed and skills_impact.readiness_after is not None:
        kpi_list.append(Kpi(key="readiness", label="Role readiness", unit="%", value=skills_impact.readiness_after,
                            previous=skills_impact.readiness_before, compared_to="today", better="up",
                            target=settings.analytics.skills.target_readiness,
                            note=f"{skills_impact.trained} trained" if skills_impact.trained else "with the new hires"))
    if not has_costs:
        for k in kpi_list:
            if k.unit == "TRY" and k.key != "revenue_at_risk":
                k.value = k.previous = None

    costs = [CostLine(key="labor", label=COST_LABELS["labor"], baseline=round(sum(base.total.pay), 0),
                      scenario=round(sum(final.total.pay), 0)),
             CostLine(key="overtime", label=COST_LABELS["overtime"], baseline=round(sum(base.total.overtime_pay), 0),
                      scenario=round(sum(final.total.overtime_pay), 0))]
    costs += [CostLine(key=k, label=COST_LABELS[k], baseline=round(sum(base.total.one_off[k]), 0),
                       scenario=round(sum(final.total.one_off[k]), 0))
              for k in sim.ONE_OFFS if sum(base.total.one_off[k]) or sum(final.total.one_off[k])]

    months = []
    for t in range(h):
        months.append(ScenarioMonth(
            month=labels[t], baseline_headcount=round(base.total.headcount[t], 1),
            headcount=round(final.total.headcount[t], 1), demand=round(final.total.demand[t], 1),
            baseline_exits=round(base.total.exits[t], 2), exits=round(final.total.exits[t], 2),
            hires=round(final.total.hires[t], 1), layoffs=round(final.total.layoffs[t], 1),
            baseline_cost=round(base.total.cost()[t], 0), cost=round(final.total.cost()[t], 0),
            one_off=round(sum(final.total.one_off[k][t] for k in sim.ONE_OFFS), 0),
            revenue=round(revenue[t], 0) if revenue[t] is not None else None,
            baseline_revenue_at_risk=round(base.revenue_at_risk[t], 0),
            revenue_at_risk=round(final.revenue_at_risk[t], 0),
            baseline_overtime=_overtime_per_person(base.total, t), overtime=_overtime_per_person(final.total, t)))

    # ----- Departments -----
    touched: dict[int, list[str]] = defaultdict(list)
    for lever, c in zip(p.levers, p.changes):
        label = _label(c, names)
        for u in [*lever.units, *([lever.target] if lever.target else [])]:
            touched[u].append(label)
    experts = skills.scarce_experts(ctx.db, settings) if any(c.kind in ("reduce", "freeze", "transfer")
                                                             for c in p.changes) else {}
    rows = []
    for dep, depth in _tree_order(ms.departments, set(by_id)):
        u = by_id[dep.id]
        b, s = base.units[u.id], final.units[u.id]
        if not (u.current or s.headcount[-1] >= 0.5 or b.headcount[-1] >= 0.5):
            continue
        hidden = u.current < k_min
        row = DepartmentImpact(
            department_id=u.id, name=dep.name, parent_id=dep.parent_id, depth=depth, current=u.current,
            baseline_end=round(b.headcount[-1], 1), end=round(s.headcount[-1], 1), demand_end=round(s.demand[-1], 1),
            planned_seats=u.planned_seats, baseline_exits=round(sum(b.exits), 1), exits=round(sum(s.exits), 1),
            baseline_attrition=_annual(b.exits, b.headcount, u.current), attrition=_annual(s.exits, s.headcount, u.current),
            baseline_cost=None if hidden or not has_costs else round(sum(b.cost()) + sum(sum(v) for v in b.one_off.values()), 0),
            cost=None if hidden or not has_costs else round(sum(s.cost()) + sum(sum(v) for v in s.one_off.values()), 0),
            baseline_overtime=None if hidden else _overtime_per_person(b, h - 1),
            overtime=None if hidden else _overtime_per_person(s, h - 1),
            model_effect=None if hidden or u.id not in p.model_effects else round(100 * (p.model_effects[u.id] - 1), 1),
            unfilled=round(sum(s.shortfall) - sum(b.shortfall), 1), changes=touched.get(u.id, []), suppressed=hidden)
        undone = (sum(s.shortfall) - sum(s.vacancy)) - (sum(b.shortfall) - sum(b.vacancy))
        if u.id in touched and not hidden:
            if undone >= 1:
                row.flags.append("understaffed")
            if row.overtime is not None and row.baseline_overtime is not None and row.overtime - row.baseline_overtime >= 1 \
                    and row.overtime > settings.analytics.targets.overtime_hours_per_employee:
                row.flags.append("overtime")
            if row.model_effect is not None and row.model_effect >= 5:
                row.flags.append("attrition_up")
            if row.model_effect is not None and row.model_effect <= -5:
                row.flags.append("attrition_down")
            if u.planned_seats and row.end >= u.planned_seats + 1 and row.end > row.baseline_end + 0.5:
                row.flags.append("seats")
            if u.id in experts and any(c.kind in ("reduce", "freeze") and c.department_id is not None
                                       and u.id in kpis.subtree(ctx.departments, c.department_id)
                                       or c.kind == "transfer" and c.department_id == u.id for c in p.changes):
                row.flags.append("experts")
        rows.append(row)

    # ----- Each change alone, and the overrides of the objectives -----
    change_rows = []
    total_alone = 0.0
    for i, c in enumerate(p.changes):
        alone = _projected(ctx, spec, only=i)
        change_rows.append(_change_impact(i, c, _label(c, names), alone, p.affected[i], k_min, has_costs))
        total_alone += alone.final.net_against(alone.baseline)
    if spec.revenue_growth_pct is not None or spec.salary_increase_pct is not None:
        alone = _projected(ctx, spec, only=-1)
        o = ms.objectives
        parts = ([f"revenue growth {spec.revenue_growth_pct:+g} % a year instead of {o.revenue_growth_pct:+g} %"]
                 if spec.revenue_growth_pct is not None else []) \
            + ([f"pay raise {spec.salary_increase_pct:g} % instead of {o.salary_increase_pct:g} %"]
               if spec.salary_increase_pct is not None else [])
        label = f"Objectives: {' and '.join(parts)}"
        change_rows.append(_change_impact(len(p.changes), ChangeIn(kind="raise", start_month=labels[0]), label,
                                          alone, None, k_min, has_costs, kind="objectives"))
        total_alone += alone.final.net_against(alone.baseline)
    interaction = round(net - total_alone, 0) if len(change_rows) > 1 else None

    # ----- Sensitivity: how the net impact moves with the assumptions -----
    sensitivity = _sensitivity(ctx, spec, cfg, bool(p.model_effects)) if change_rows else []

    alerts = _alerts(ctx, p, names, rows, impact, share_b, share_s, experts, view)
    _hire_days, lead = ms.lead_time({d.id for d in ms.departments})
    o = ms.objectives
    plan_name = ms.plan.name if ms.plan else None
    basis = Basis(scenario_id=scenario.id if scenario else None, name=spec.name, status=scenario.status if scenario else None,
                  plan_id=ms.plan.id if ms.plan else None, plan_name=plan_name, horizon_months=h, months=labels,
                  revenue_growth_pct=round(world.revenue_growth_pct, 1),
                  productivity_change_pct=round(o.productivity_change_pct, 1),
                  salary_increase_pct=world.salary_increase_pct, salary_increase_month=o.salary_increase_month,
                  employees=current, min_group_size=k_min)
    total_pm = sum(ms.company_timeline.average(m) for m in ms.history)
    exits_hist = sum(ms.company_timeline.left(*kpis.bounds(m)) for m in ms.history)
    method = Method(
        history=f"{kpis.label(ms.history[0])} – {kpis.label(ms.history[-1])}",
        attrition_rate=fc.annual_percent(fc.monthly_rate(exits_hist, total_pm)),
        voluntary_share=round(100 * world.voluntary_share, 1),
        cost_per_head=round(ms.company_base, 0) if ms.company_base else None,
        revenue_per_employee=round(world.revenue_per_employee, 0) if world.revenue_per_employee else None,
        lead_time_days=round(lead, 0), fte_hours=round(world.fte_hours, 1) if world.fte_hours else None,
        hiring_cost_months=cfg.hiring_cost_months, severance_months=cfg.severance_months,
        overtime_absorption=cfg.overtime_absorption, unfilled_revenue_share=cfg.unfilled_revenue_share,
        overtime_multiplier=world.overtime_multiplier, model=view is not None,
        model_auc=view.auc if view else None, model_people=len(view.people) if view else 0)
    return SimulationResult(basis=basis, impact=impact, kpis=kpi_list, costs=costs, months=months, departments=rows,
                            changes=change_rows, interaction=interaction, skills=skills_impact, sensitivity=sensitivity,
                            alerts=alerts, method=method, as_of=ms.today, generated_at=utcnow())


def _summary(h: int, net: float, labor: float, one_off: float, risk: float, avoided: float, overtime: float | None,
             headcount: float) -> str:
    parts = []
    cost = labor + one_off
    if abs(cost) >= 1:
        parts.append(f"costs {_money(abs(cost))} {'more' if cost > 0 else 'less'} than the plan "
                     f"(labor {'+' if labor >= 0 else ''}{_money(labor)}, one-off {'+' if one_off >= 0 else ''}{_money(one_off)})")
    if abs(risk) >= 1:
        parts.append(f"{'puts' if risk > 0 else 'protects'} {_money(abs(risk))} of revenue "
                     f"{'at risk' if risk > 0 else 'that unfilled work and vacancies would lose'}")
    if abs(avoided) >= 0.5:
        parts.append(f"{'avoids' if avoided > 0 else 'adds'} {abs(avoided):.1f} exits")
    if overtime is not None and abs(overtime) >= 0.5:
        parts.append(f"{'cuts' if overtime < 0 else 'raises'} overtime by {abs(overtime):.1f} h a person a month")
    if abs(headcount) >= 0.5:
        parts.append(f"ends with {abs(headcount):.0f} {'more' if headcount > 0 else 'fewer'} people")
    text = f"Over {h} months the scenario " + (", ".join(parts) if parts else "changes nothing measurable")
    verdict = "better" if net > 0 else "worse"
    return f"{text}. Net: {_money(abs(net))} {verdict} than the plan." if abs(net) >= 1 else f"{text}."


def _change_impact(i: int, c: ChangeIn, label: str, alone: _Projection, affected: int | None, k_min: int,
                   has_costs: bool, kind: str | None = None) -> ChangeImpact:
    b, s = alone.baseline, alone.final
    notes = []
    for u, factor in sorted(alone.model_effects.items(), key=lambda x: x[1]):
        unit = next(x for x in alone.units if x.id == u)
        if unit.current >= k_min:
            notes.append(f"model: voluntary attrition {100 * (factor - 1):+.0f} % in {_unit_name(alone, u)}")
    hidden = c.kind == "pay_equity" and affected is not None and 0 < affected < k_min
    labor = sum(s.total.cost()) - sum(b.total.cost())
    one_off = s.total.one_off_total() - b.total.one_off_total()
    net = s.net_against(b)
    return ChangeImpact(index=i, kind=kind or c.kind, label=label,
                        headcount_end=round(s.total.headcount[-1] - b.total.headcount[-1], 1),
                        labor_cost=None if hidden or not has_costs else round(labor, 0),
                        one_off=None if hidden or not has_costs else round(one_off, 0),
                        revenue_at_risk=round(sum(s.revenue_at_risk) - sum(b.revenue_at_risk), 0),
                        exits=round(sum(s.total.exits) - sum(b.total.exits), 1),
                        net=None if hidden or not has_costs else round(net, 0), people=affected, notes=notes,
                        suppressed=hidden)


def _unit_name(p: _Projection, unit_id: int) -> str:
    return next((d.name for d in p.measured.departments if d.id == unit_id), "?")


def _sensitivity(ctx: _Context, spec: ScenarioIn, cfg, has_effects: bool) -> list[Sensitivity]:
    a, g, e = cfg.sensitivity_attrition_pct / 100, cfg.sensitivity_growth_pts, cfg.sensitivity_effect_pct / 100
    cases = [
        ("attrition", "Attrition", f"{-cfg.sensitivity_attrition_pct:g} %", f"+{cfg.sensitivity_attrition_pct:g} %",
         lambda w: replace(w, attrition_factor=1 - a), lambda w: replace(w, attrition_factor=1 + a), None),
        ("growth", "Revenue growth", f"{-g:g} pts", f"+{g:g} pts",
         lambda w: _growth(w, -g), lambda w: _growth(w, g), None),
        ("hiring_cost", "Cost of a hire", f"{0.5 * cfg.hiring_cost_months:g} months of pay",
         f"{1.5 * cfg.hiring_cost_months:g} months of pay",
         lambda w: replace(w, hiring_cost_months=0.5 * w.hiring_cost_months),
         lambda w: replace(w, hiring_cost_months=1.5 * w.hiring_cost_months), None),
        ("unfilled", "Revenue lost to unfilled work", f"{50 * cfg.unfilled_revenue_share:g} %",
         f"{min(100.0, 150 * cfg.unfilled_revenue_share):g} %",
         lambda w: replace(w, unfilled_share=0.5 * w.unfilled_share),
         lambda w: replace(w, unfilled_share=min(1.0, 1.5 * w.unfilled_share)), None),
    ]
    if has_effects:
        cases.append(("effects", "Behavioural effects (attrition model)", f"{100 - 100 * e:g} % of the estimate",
                      f"{100 + 100 * e:g} % of the estimate", None, None, (1 - e, 1 + e)))
    out = []
    for key, label, low_label, high_label, low, high, strengths in cases:
        if strengths:
            lo = _projected(ctx, spec, strength=strengths[0])
            hi = _projected(ctx, spec, strength=strengths[1])
        else:
            lo, hi = _projected(ctx, spec, world_change=low), _projected(ctx, spec, world_change=high)
        out.append(Sensitivity(key=key, assumption=label, low_label=low_label, high_label=high_label,
                               net_low=round(lo.final.net_against(lo.baseline), 0),
                               net_high=round(hi.final.net_against(hi.baseline), 0)))
    return sorted(out, key=lambda x: -abs(x.net_high - x.net_low))


def _growth(world: sim.World, points: float) -> sim.World:
    return replace(world, revenue_growth_pct=world.revenue_growth_pct + points)


# ---------- Decision support ----------

def _alerts(ctx: _Context, p: _Projection, names: _Names, rows: list[DepartmentImpact], impact: Impact,
            share_b, share_s, experts, view) -> list[Alert]:
    settings = ctx.settings
    ms = p.measured
    today = ms.today
    h = len(ms.future)
    alerts = []
    _days, lead = ms.lead_time({d.id for d in ms.departments})
    for c, lever in zip(p.changes, p.levers):
        if lever.t0 >= h:
            alerts.append(Alert(level="info", indicator="Horizon", message=(
                f"“{_label(c, names)}” starts after the horizon ({_month_text(kpis.label(ms.future[-1]))}): "
                "choose a longer horizon to see its effect.")))
            continue
        if c.kind == "hire" and lever.t0 >= 0:
            first_day = kpis.bounds(ms.future[lever.t0])[0]
            start_by = first_day - timedelta(days=round(lead))
            dep = names.departments.get(c.department_id, "")
            if start_by < today:
                alerts.append(Alert(level="critical", indicator=dep, department_id=c.department_id, message=(
                    f"{dep}: {_people(c.people)} from {_month_text(c.start_month)} would have needed recruiting to "
                    f"start by {start_by:%d %b %Y} (lead time {lead:.0f} days). Start now and expect them about "
                    f"{_month_text(kpis.label(_month_of(today + timedelta(days=round(lead)))))}.")))
            elif start_by <= today + timedelta(days=30):
                alerts.append(Alert(level="warning", indicator=dep, department_id=c.department_id, message=(
                    f"{dep}: open the requisition by {start_by:%d %b %Y} to have {_people(c.people)} "
                    f"in {_month_text(c.start_month)} (lead time {lead:.0f} days).")))
        if c.kind == "reduce" and c.mode == "layoff":
            unit = next((u for u in p.units if u.id == c.department_id), None)
            months = (c.people / (unit.current * unit.rate)) if unit and unit.current and unit.rate else None
            dep = names.departments.get(c.department_id, "")
            cost = c.people * ctx.cfg.severance_months * (unit.base_cost if unit else 0)
            alerts.append(Alert(level="warning", indicator=dep, department_id=c.department_id, message=(
                f"{dep}: laying off {_people(c.people)} costs about {_money(cost)} in severance and needs notice periods "
                "and a fair selection"
                + (f"; at today's attrition the same reduction comes from not replacing leavers in about "
                   f"{months:.0f} months." if months else "."))))
    for r in rows:
        if r.suppressed:
            continue
        if "experts" in r.flags:
            listed = ", ".join(f"{name} ({n} of {total} experts)" for name, n, total in experts.get(r.department_id, [])[:3])
            alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name} holds scarce know-how: {listed}. A reduction or freeze there may take it away; "
                "plan knowledge transfer or exclude these roles.")))
        if "understaffed" in r.flags:
            worth = r.unfilled * (p.world.revenue_per_employee or 0) * p.world.unfilled_share
            alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: {r.unfilled:.1f} more person-months of work stay undone than with the plan "
                f"(about {_money(worth)} of revenue at risk); the rest of the team absorbs part of it as overtime.")))
        if "overtime" in r.flags:
            alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: overtime would rise to {r.overtime:g} h a person a month (plan {r.baseline_overtime:g} h, "
                f"target {settings.analytics.targets.overtime_hours_per_employee:g} h).")))
        if "attrition_up" in r.flags:
            alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: the attrition model expects {r.model_effect:+g} % voluntary exits (more workload).")))
        if "attrition_down" in r.flags:
            alerts.append(Alert(level="info", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: the attrition model expects {r.model_effect:+g} % voluntary exits "
                f"({r.baseline_exits - r.exits:.1f} fewer exits over the horizon).")))
        if "seats" in r.flags:
            alerts.append(Alert(level="info", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name} would have {r.end:.0f} people but {r.planned_seats} planned seats: raise the planned "
                "headcount of its positions when the scenario is accepted.")))
    o = ms.objectives
    if p.world.salary_increase_pct < o.salary_increase_pct:
        saved = sum(p.baseline.total.cost()) - sum(sim.run(p.units, replace(p.world_base, salary_increase_pct=p.world.salary_increase_pct),
                                                        [], None, p.baseline).total.cost())
        alerts.append(Alert(level="warning", indicator="Pay raise", message=(
            f"A raise of {p.world.salary_increase_pct:g} % instead of {o.salary_increase_pct:g} % saves about "
            f"{_money(saved)} of pay, but the attrition model does not measure the size of a raise: pay that falls behind "
            "the market raises attrition. Check it against the salary survey before deciding.")))
    if share_s is not None and share_b is not None and share_s - share_b >= 1:
        alerts.append(Alert(level="warning", indicator="Costs", message=(
            f"Labor cost would be {share_s:g} % of revenue (plan {share_b:g} %).")))
    if view is None and any(c.kind in MODEL_KINDS for c in p.changes):
        alerts.append(Alert(level="info", indicator="Attrition model", message=(
            "No attrition model is trained: the effects of workload and pay on exits are not estimated. "
            "Train one under Attrition risk.")))
    if impact.cost_per_avoided_exit:
        alerts.append(Alert(level="info", indicator="Retention", message=(
            f"After what fewer exits save (about {_money(_exit_cost(p))} each in hiring and the empty seat), each "
            f"avoided exit still costs about {_money(impact.cost_per_avoided_exit)}. The figures leave out what an "
            "exit takes beyond that: know-how, the team's workload, the time a new person needs.")))
    elif impact.exits_avoided >= 0.5 and impact.net > 0:
        alerts.append(Alert(level="info", indicator="Retention", message=(
            f"The {impact.exits_avoided:g} avoided exits help pay for the changes: each exit costs about "
            f"{_money(_exit_cost(p))} in hiring and the empty seat.")))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(_grouped(alerts, rows, p), key=lambda x: (order[x.level], x.department_id is not None))


GROUPS = {"understaffed": ("Unfilled work", "warning"), "attrition_up": ("Attrition", "warning"),
          "attrition_down": ("Attrition", "info"), "overtime": ("Overtime", "warning")}


def _grouped(alerts: list[Alert], rows: list[DepartmentImpact], p: _Projection) -> list[Alert]:
    """One alert per finding when three or more departments share it (e.g. a company-wide freeze)."""
    out = list(alerts)
    worth = (p.world.revenue_per_employee or 0) * p.world.unfilled_share
    for flag, (indicator, level) in GROUPS.items():
        flagged = [r for r in rows if flag in r.flags and not r.suppressed]
        if len(flagged) < 3:
            continue
        ids = {r.department_id for r in flagged}
        out = [a for a in out if not (a.department_id in ids and a.message.startswith(tuple(f"{r.name}" for r in flagged))
                                      and _flag_of(a) == flag)]
        if flag == "understaffed":
            ranked = sorted(flagged, key=lambda r: -r.unfilled)
            listed = ", ".join(f"{r.name} {r.unfilled:.1f}" for r in ranked[:5])
            total = sum(r.unfilled for r in flagged)
            text = (f"Work stays undone in {len(flagged)} departments: {listed} person-months"
                    f"{' and more' if len(flagged) > 5 else ''} (about {_money(total * worth)} of revenue at risk).")
        elif flag == "overtime":
            listed = ", ".join(f"{r.name} {r.overtime:g} h" for r in flagged[:5])
            text = f"Overtime rises above the target in {len(flagged)} departments: {listed} a person a month."
        else:
            ranked = sorted(flagged, key=lambda r: -abs(r.model_effect or 0))
            listed = ", ".join(f"{r.name} {r.model_effect:+g} %" for r in ranked[:5])
            text = (f"The attrition model expects {'more' if flag == 'attrition_up' else 'fewer'} voluntary exits in "
                    f"{len(flagged)} departments: {listed}{' and more' if len(flagged) > 5 else ''}.")
        out.append(Alert(level=level, indicator=indicator, message=text))
    return out


def _flag_of(a: Alert) -> str | None:
    if "work stay undone" in a.message:
        return "understaffed"
    if "overtime would rise" in a.message:
        return "overtime"
    if "voluntary exits (more workload)" in a.message:
        return "attrition_up"
    if "fewer exits over the horizon" in a.message:
        return "attrition_down"
    return None


def _month_of(day: date) -> tuple[int, int]:
    return (day.year, day.month)


def _exit_cost(p: _Projection) -> float:
    """What one replaced exit costs on average: hiring plus the revenue of the empty seat."""
    w = p.world
    per_head = sum(u.base_cost * u.current for u in p.units) / max(sum(u.current for u in p.units), 1)
    return w.hiring_cost_months * per_head + w.lead_months * (w.revenue_per_employee or 0) * w.unfilled_share


# ====================================================================================
# Comparison (FR-ANL-31)
# ====================================================================================

def compare(db: Session, settings: Settings, user, ids: list[int]) -> Comparison:
    """The baseline and up to six scenarios side by side, with the best value of each measure marked."""
    if not ids:
        raise ValidationFailed("Choose at least one scenario")
    if len(ids) > 6:
        raise ValidationFailed("Compare at most six scenarios")
    scenarios = repo.by_ids(db, ids)
    if len(scenarios) != len(set(ids)):
        raise NotFound("Scenario not found")
    ctx = _Context(db, settings)
    names = _names(db)
    plans = {(s.plan_id, s.horizon_months) for s in scenarios}
    note = None
    if len(plans) > 1:
        note = "The scenarios start from different plans or horizons: each is measured against its own plan."
    rows = []
    first = None
    for s in scenarios:
        spec = _as_input(s)
        spec = spec.model_copy(update={"changes": _check(db, settings, spec, names)})
        p = _projected(ctx, spec)
        if first is None:
            first = p
            rows.append(_comparison_row(None, "Plan without changes" if p.measured.plan else "Trend without changes",
                                        None, 0, p.baseline, p.world_base, p.baseline, None, ctx))
        readiness = None
        if p.skills_trainings or p.skills_hires:
            w = ctx.skills(p.skills_trainings, p.skills_hires)
            readiness = None if w.hidden else w.readiness_after
        rows.append(_comparison_row(s.id, s.name, s.status, len(s.changes), p.final, p.world, p.baseline, readiness, ctx))
    has_costs = first.measured.company_base is not None if first else False
    if not has_costs:
        for r in rows:
            r.labor_cost = r.one_off = r.total_cost = None
    for key, better in (("net", max), ("total_cost", min), ("revenue_at_risk", min), ("exits", min),
                        ("overtime", min), ("readiness", max)):
        values = [getattr(r, key) for r in rows if getattr(r, key) is not None]
        if len(values) > 1 and len(set(values)) > 1:
            best = better(values)
            for r in rows:
                if getattr(r, key) == best:
                    r.best.append(key)
    plan = first.measured.plan if first else None
    return Comparison(plan_name=plan.name if plan else None, horizon_months=first.measured.horizon if first else 12,
                      rows=rows, note=note)


def _comparison_row(scenario_id, name, status, changes, o: sim.Outcome, world: sim.World, baseline: sim.Outcome,
                    readiness, ctx) -> ComparisonRow:
    h = len(o.total.headcount)
    cost = sum(o.total.cost())
    return ComparisonRow(
        scenario_id=scenario_id, name=name, status=status, changes=changes,
        headcount_end=round(o.total.headcount[-1], 1), labor_cost=round(cost, 0),
        one_off=round(o.total.one_off_total(), 0), total_cost=round(cost + o.total.one_off_total(), 0),
        exits=round(sum(o.total.exits), 1), revenue_at_risk=round(sum(o.revenue_at_risk), 0),
        cost_share=kpis.rate(cost, sum(world.revenue)) if None not in world.revenue else None,
        overtime=_overtime_per_person(o.total, h - 1), readiness=readiness, net=round(o.net_against(baseline), 0))


# ====================================================================================
# Export
# ====================================================================================

def _cell(value) -> str:
    return "" if value is None else str(value)


def result_csv(db: Session, settings: Settings, user, scenario_id: int) -> tuple[str, str]:
    """The simulated impact of a saved scenario as CSV, without names. Exports are audited."""
    s = _get(db, scenario_id)
    data = simulate_saved(db, settings, user, scenario_id)
    out = io.StringIO()
    writer = csv.writer(out)
    b = data.basis
    writer.writerow(["Scenario", s.name, "status", s.status, "as of", data.as_of.isoformat()])
    writer.writerow(["starts from", b.plan_name or "historical trend", "horizon months", b.horizon_months,
                     "revenue growth %", b.revenue_growth_pct, "salary increase %", b.salary_increase_pct])
    writer.writerow([])
    writer.writerow(["change", "kind", "people", "headcount_end", "labor_cost", "one_off", "revenue_at_risk", "exits",
                     "net"])
    for c in data.changes:
        writer.writerow([c.label, c.kind, _cell(c.people), c.headcount_end, _cell(c.labor_cost), _cell(c.one_off),
                         c.revenue_at_risk, c.exits, _cell(c.net)])
    writer.writerow([])
    i = data.impact
    writer.writerow(["net impact", i.net, "verdict", i.verdict, "labor cost", i.labor_cost, "one-off", i.one_off,
                     "revenue at risk", i.revenue_at_risk, "exits avoided", i.exits_avoided])
    writer.writerow([])
    writer.writerow(["indicator", "scenario", "plan", "unit"])
    for k in data.kpis:
        writer.writerow([k.label, _cell(k.value), _cell(k.previous), k.unit])
    writer.writerow([])
    writer.writerow(["cost", "plan", "scenario"])
    for c in data.costs:
        writer.writerow([c.label, c.baseline, c.scenario])
    writer.writerow([])
    columns = ["month", "baseline_headcount", "headcount", "demand", "baseline_exits", "exits", "hires", "layoffs",
               "baseline_cost", "cost", "one_off", "revenue", "baseline_revenue_at_risk", "revenue_at_risk",
               "baseline_overtime", "overtime"]
    writer.writerow(columns)
    for m in data.months:
        writer.writerow([_cell(getattr(m, c)) for c in columns])
    writer.writerow([])
    columns = ["name", "current", "baseline_end", "end", "demand_end", "baseline_exits", "exits", "baseline_attrition",
               "attrition", "baseline_cost", "cost", "baseline_overtime", "overtime", "model_effect"]
    writer.writerow(["department", *columns[1:], "flags"])
    for r in data.departments:
        writer.writerow([_cell(getattr(r, c)) for c in columns] + [" ".join(r.flags)])
    writer.writerow([])
    writer.writerow(["assumption", "low", "net impact", "high", "net impact"])
    for x in data.sensitivity:
        writer.writerow([x.assumption, x.low_label, x.net_low, x.high_label, x.net_high])
    audit.record(db, "analytics.scenario_exported", user, "scenario", s.id, s.name)
    db.commit()
    slug = "".join(ch if ch.isalnum() else "-" for ch in s.name.lower()).strip("-")[:40]
    return f"scenario-{slug}-{data.as_of.isoformat()}.csv", out.getvalue()

