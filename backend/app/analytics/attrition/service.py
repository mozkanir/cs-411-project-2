"""Employee retention & attrition prediction (feature 3.2.3, FR-ANL-15…20).

Model runs (FR-ANL-15, FR-ANL-16): HR starts a run of the pipeline in ``pipeline.py``. The run, its
quality figures and the risk of every current employee are saved in one transaction; if the
pipeline fails (e.g. too little history), nothing changes and the previous model stays active
(NFR-REL-04). Scores of runs older than the previous one are deleted (NFR-PRV-09).

Who sees what (AD-21, NFR-PRV-08, NFR-PRV-09):
- HR and executives see the aggregated overview of the company or a department; managers see it
  for their own organization. Figures of groups under ``min_group_size`` are hidden.
- Individual risks are personal data. HR sees everyone in the chosen scope; a manager sees only
  their direct reports, without pay values (as with salaries, NFR-PRV-04). Executives see no
  individual risk. Nobody sees their own risk, and an employee is never told their score.
- Every view of individual risks and every export is audited.
- A risk is a prompt for a conversation, never a decision: the system suggests retention actions,
  people decide and record them (human oversight; no automated decisions about a person).
"""

import csv
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.analytics.attrition import features as ft
from app.analytics.attrition import model as ml
from app.analytics.attrition import pipeline
from app.analytics.attrition import repository as repo
from app.analytics.attrition.models import ActionStatus, AttritionModelRun, AttritionScore, RetentionAction, RunStatus
from app.analytics.attrition.schemas import (
    ACTION_LABELS,
    ActionIn,
    ActionOut,
    ActionSummary,
    ActionType,
    ActionUpdate,
    CalibrationBin,
    DepartmentRisk,
    Factor,
    FeatureEffect,
    Holdout,
    ModelRunOut,
    PeoplePage,
    PersonRisk,
    PersonRiskDetail,
    RiskOverview,
    RiskScope,
    ScorePoint,
    SinceRun,
    Suggestion,
)
from app.analytics.dashboard import kpis
from app.analytics.dashboard.schemas import Alert, Band, Kpi
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import fold, utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.talent.career import service as career
from app.talent.performance import service as performance

SEE_ALL = (Role.HR, Role.EXECUTIVE)
DISTRIBUTION = [(0, 10), (10, 20), (20, 30), (30, 40), (40, 50), (50, 101)]
READINESS = {"ready_now": "ready now", "one_to_two_years": "ready in 1–2 years", "three_plus_years": "ready in 3+ years"}


def _today() -> date:
    return date.today()


def _employed_on(record, day: date) -> bool:
    return record.hire_date <= day and (record.termination_date is None or record.termination_date > day)


# ====================================================================================
# Model runs (FR-ANL-15, FR-ANL-16)
# ====================================================================================

def _effects(run: AttritionModelRun) -> list[FeatureEffect]:
    rows = {c["key"]: c for c in json.loads(run.coefficients)}
    out = []
    for f in ft.FEATURES:
        c = rows.get(f.key)
        if c is None:
            continue
        per_step = c["coefficient"] / c["std"] * f.step
        out.append(FeatureEffect(key=f.key, label=f.label, unit=f.unit, coefficient=round(c["coefficient"], 3),
                                 odds_ratio=round(2.718281828 ** per_step, 2), step_label=f.step_label,
                                 direction="raises" if per_step > 0 else "lowers", average=round(c["mean"], 2),
                                 action=f.action))
    return sorted(out, key=lambda e: -abs(e.coefficient))


def _run_out(run: AttritionModelRun, settings: Settings) -> ModelRunOut:
    age = (_today() - run.as_of).days
    holdout = json.loads(run.holdout) if run.holdout else None
    return ModelRunOut(
        id=run.id, status=run.status, as_of=run.as_of, trained_at=run.created_at, trained_by_name=run.trained_by_name,
        training_period=f"{run.training_start} – {run.training_end}", horizon_months=run.horizon_months,
        rows=run.rows, exits=run.exits, people=run.people, scored=run.scored, known_leavers=run.known_leavers,
        auc=run.auc, baseline_auc=run.baseline_auc, top_share=run.top_share,
        holdout=Holdout(**holdout) if holdout else None,
        calibration=[CalibrationBin(**b) for b in json.loads(run.calibration or "[]")],
        features=_effects(run), note=run.note, duration_seconds=run.duration_seconds, age_days=age,
        stale=run.status == RunStatus.ACTIVE and age > settings.analytics.attrition.retrain_days,
        has_scores=not run.scores_deleted,
    )


def list_runs(db: Session, settings: Settings) -> list[ModelRunOut]:
    return [_run_out(r, settings) for r in repo.runs(db)]


def train(db: Session, settings: Settings, actor, as_of: date | None = None, notify: bool = True) -> ModelRunOut:
    """Run the pipeline and make its model the active one (all or nothing, NFR-REL-04)."""
    result = pipeline.run(db, settings, as_of)  # only reads; raises when there is too little history
    previous = repo.active_run(db)
    old_levels = {s.employee_id: s.level for s in repo.scores(db, previous.id)} if previous else {}
    coefficients = [{"key": f.key, "coefficient": b, "mean": m, "std": s}
                    for f, b, m, s in zip(ft.FEATURES, result.model.coefs, result.scaler.means, result.scaler.stds)]
    run = AttritionModelRun(
        status=RunStatus.ACTIVE, as_of=result.as_of, training_start=kpis.label(result.training_months[0]),
        training_end=kpis.label(result.training_months[-1]), horizon_months=result.horizon, rows=result.rows,
        exits=result.exits, people=result.people, scored=len(result.scores), known_leavers=result.known_leavers,
        base_rate=result.base_rate, intercept=result.model.intercept, coefficients=json.dumps(coefficients),
        auc=result.auc, baseline_auc=result.baseline_auc, top_share=result.top_share,
        calibration=json.dumps(result.calibration), holdout=json.dumps(result.holdout) if result.holdout else None,
        note=" ".join(result.notes) or None, duration_seconds=result.duration, trained_by_name=actor.full_name,
    )
    # The newest run by date is active; a backfilled run (an earlier as_of) is archived right away.
    newest = previous is None or result.as_of >= previous.as_of
    if not newest:
        run.status = RunStatus.ARCHIVED
    repo.add(db, run)
    db.add_all(AttritionScore(run_id=run.id, employee_id=s.employee_id, department_id=s.department_id,
                              probability=s.probability, level=s.level,
                              factors=json.dumps([[v, c] for v, c in zip(s.values, s.contributions)]))
               for s in result.scores)
    if newest and previous is not None:
        previous.status = RunStatus.ARCHIVED
    # Data minimization: only the active and the previous run keep personal scores (NFR-PRV-09).
    keep = {r.id for r in sorted(repo.runs(db), key=lambda r: (r.as_of, r.id), reverse=True)[:2]}
    expired = [r for r in repo.runs(db) if r.id not in keep and not r.scores_deleted]
    repo.delete_scores(db, [r.id for r in expired])
    for r in expired:
        r.scores_deleted = True
    audit.record(db, "attrition_model.trained", actor, "attrition_model_run", run.id,
                 f"as of {result.as_of}, {result.rows} person-months, {result.exits} exits, AUC {result.auc}")
    if notify and newest:
        bus.publish("attrition_model.trained", db=db, actor=actor, run_id=run.id, trainer_user_id=actor.id,
                    high_risk=sum(1 for s in result.scores if s.level == "high"),
                    managers=_new_high_risk_by_manager(db, result.scores, old_levels))
    db.commit()
    return _run_out(run, settings)


def current_levels(db: Session) -> dict[int, str] | None:
    """``{employee_id: "low" | "medium" | "high"}`` from the active run, for people still employed and not
    leaving, or None without a trained model (used by skills intelligence, 3.2.4). Callers decide who may
    see a level (AD-21)."""
    run = repo.active_run(db)
    if run is None:
        return None
    today = _today()
    live = {r.id for r in employees.workforce(db, today, today) if _employed_on(r, today) and not r.termination_date}
    return {s.employee_id: s.level for s in repo.scores(db, run.id) if s.employee_id in live}


@dataclass(frozen=True)
class ModelView:
    """The active model and the feature values of the people it scored, for what-if questions (3.2.5).

    ``people`` maps an employee id to (department id, feature values in the order of ``features.FEATURES``).
    Scenario analysis changes values (less overtime, pay closer to peers, a recent raise) and compares the
    risks of groups; a caller never shows one person's value or risk (AD-21, NFR-PRV-11)."""

    run_id: int
    auc: float | None
    horizon: int
    scaler: object
    model: object
    people: dict[int, tuple[int, list]]

    def risk(self, values) -> float:
        """Probability of leaving voluntarily within the horizon for these feature values."""
        capped = [ft._capped(v, f) for v, f in zip(values, ft.FEATURES)]
        return ml.within(self.model.hazard(self.scaler.transform(capped)), self.horizon)


def model_view(db: Session) -> ModelView | None:
    """The active run as a model that can score changed feature values, or None without a model."""
    run = repo.active_run(db)
    if run is None or run.scores_deleted:
        return None
    rows = {c["key"]: c for c in json.loads(run.coefficients)}
    if set(rows) != set(ft.KEYS):
        return None
    scaler = ml.Scaler(tuple(rows[k]["mean"] for k in ft.KEYS), tuple(rows[k]["std"] for k in ft.KEYS))
    model = ml.Logistic(run.intercept, tuple(rows[k]["coefficient"] for k in ft.KEYS))
    today = _today()
    live = {r.id for r in employees.workforce(db, today, today) if _employed_on(r, today) and not r.termination_date}
    people = {s.employee_id: (s.department_id, [v for v, _c in json.loads(s.factors)])
              for s in repo.scores(db, run.id) if s.employee_id in live}
    return ModelView(run.id, run.auc, run.horizon_months, scaler, model, people)


def _new_high_risk_by_manager(db: Session, scores, old_levels: dict[int, str]) -> dict[int, int]:
    """{manager's user id: number of their direct reports who became high risk with this run}."""
    new = [s.employee_id for s in scores if s.level == "high" and old_levels.get(s.employee_id) != "high"]
    people = employees.directory(db, new)
    managers = employees.directory(db, {p.manager_id for p in people.values() if p.manager_id})
    out = Counter(managers[p.manager_id].user_id for p in people.values() if p.manager_id in managers)
    return dict(out)


# ====================================================================================
# Scope and privacy (AD-21)
# ====================================================================================

@dataclass
class _Scope:
    label: str
    department_id: int | None
    manager_scope: bool
    members: set[int]          # active people in the scope (aggregates)
    department_ids: set[int]
    visible: set[int]          # people whose individual risk the viewer may see
    me: int | None
    hr: bool


def _reports(records, manager_id: int) -> list:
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


def _scope(db: Session, user, department_id: int | None, active, departments) -> _Scope:
    department = organization.get_department(db, department_id) if department_id else None
    me = employees.viewer_record(db, user)
    me_id = me.id if me else None
    hr = user.has_any_role(Role.HR)
    if user.has_any_role(*SEE_ALL):
        if department is None:
            ids, label = {d.id for d in departments}, "Whole company"
        else:
            ids = kpis.subtree(departments, department.id)
            label = department.name + (" with sub-departments" if len(ids) > 1 else "")
        members = {r.id for r in active if r.department_id in ids}
        visible = (members - {me_id}) if hr else set()
        return _Scope(label, department_id, False, members, ids, visible, me_id, hr)
    if me is None or not user.has_any_role(Role.MANAGER):
        raise PermissionDenied("Attrition risk is for HR, executives and managers")
    tree = _reports(active, me.id)
    if not tree:
        raise PermissionDenied("Nobody reports to you yet, so there is no team to analyse")
    label = "Your organization"
    if department is not None:
        ids = kpis.subtree(departments, department.id)
        tree = [r for r in tree if r.department_id in ids]
        label += f" in {department.name}"
    direct = {r.id for r in active if r.manager_id == me.id}
    return _Scope(label, department_id, True, {r.id for r in tree}, {r.department_id for r in tree},
                  direct & {r.id for r in tree}, me_id, False)


def _can_see_person(db: Session, user, employee) -> bool:
    if employee.user_id == user.id:
        return False  # nobody sees their own risk
    if user.has_any_role(Role.HR):
        return True
    me = employees.viewer_record(db, user)
    return me is not None and employee.manager_id == me.id


# ====================================================================================
# Shared pieces
# ====================================================================================

@dataclass
class _Context:
    run: AttritionModelRun | None
    previous: AttritionModelRun | None
    scores: dict[int, AttritionScore]          # current scores of people employed today
    previous_scores: dict[int, AttritionScore]
    records: list
    active: list
    leaving: set[int]
    effects: list[FeatureEffect]
    means: dict[str, float]


def _context(db: Session) -> _Context:
    today = _today()
    records = employees.workforce(db, today - timedelta(days=400), today)
    active = [r for r in records if _employed_on(r, today)]
    leaving = {r.id for r in active if r.termination_date}
    run = repo.active_run(db)
    previous = repo.previous_run(db, run) if run else None
    live = {r.id for r in active} - leaving
    scores = {s.employee_id: s for s in repo.scores(db, run.id) if s.employee_id in live} if run else {}
    previous_scores = {s.employee_id: s for s in repo.scores(db, previous.id)} if previous else {}
    means = {c["key"]: c["mean"] for c in json.loads(run.coefficients)} if run else {}
    return _Context(run, previous, scores, previous_scores, records, active, leaving,
                    _effects(run) if run else [], means)


def _factors(score: AttritionScore, means: dict[str, float], show_pay: bool) -> list[Factor]:
    values = json.loads(score.factors)
    out = [Factor(key=f.key, label=f.label, text=ft.describe(f.key, v, means.get(f.key), show_pay), contribution=c)
           for f, (v, c) in zip(ft.FEATURES, values)]
    return sorted(out, key=lambda x: -x.contribution)


def _main_factor(score: AttritionScore) -> str | None:
    contributions = [c for _v, c in json.loads(score.factors)]
    best = max(range(len(contributions)), key=lambda i: contributions[i]) if contributions else None
    return ft.FEATURES[best].key if best is not None and contributions[best] > 0 else None


def _critical_roles(db: Session, records) -> dict[int, tuple[str, str]]:
    """{employee id: (role, sentence)} for holders and successors of critical positions (talent.career)."""
    roles = {}
    holders = defaultdict(list)
    for r in records:
        holders[r.position_id].append(r.id)
    for c in career.succession_coverage(db):
        for employee_id in holders.get(c.position_id, []):
            roles[employee_id] = (f"Holds {c.position_title}, a critical position",
                                  f"The holder of {c.position_title}, a critical position,")
        for s in c.successors:
            ready = READINESS.get(s.readiness, s.readiness)
            roles.setdefault(s.employee_id, (f"Successor for {c.position_title} ({ready})",
                                             f"A successor for {c.position_title} ({ready})"))
    return roles


def _action_out(a: RetentionAction, person, user, can_edit: bool) -> ActionOut:
    return ActionOut(
        id=a.id, employee_id=a.employee_id, employee_name=person.full_name if person else "",
        department_name=person.department_name if person else "", action_type=a.action_type,
        action_label=ACTION_LABELS.get(a.action_type, a.action_type), note=a.note, due_date=a.due_date,
        status=a.status, overdue=a.status == ActionStatus.PLANNED and a.due_date < _today(),
        risk=round(100 * a.risk, 1) if a.risk is not None else None, created_by_name=a.created_by_name,
        created_at=a.created_at, completed_at=a.completed_at, outcome=a.outcome, can_edit=can_edit,
    )


def _voluntary_exits(records, involuntary: set[str], first: date, last: date) -> list:
    return [r for r in records if r.termination_date and first <= r.termination_date <= last
            and (r.termination_reason or "").strip() not in involuntary]


# ====================================================================================
# Overview (FR-ANL-17, FR-ANL-20)
# ====================================================================================

def overview(db: Session, settings: Settings, user, department_id: int | None = None) -> RiskOverview:
    cfg = settings.analytics.attrition
    k = settings.analytics.min_group_size
    today = _today()
    ctx = _context(db)
    departments = organization.list_departments(db)
    scope = _scope(db, user, department_id, ctx.active, departments)
    small = len(scope.members) < k
    run = ctx.run
    risk_scope = RiskScope(label=scope.label, department_id=department_id, manager_scope=scope.manager_scope,
                           employees=sum(1 for e in scope.members if e in ctx.scores), min_group_size=k,
                           can_see_people=bool(scope.visible), can_train=user.has_any_role(Role.HR))
    if run is None:
        alerts = [Alert(level="info", indicator="Model", message=(
            "No attrition model has been trained yet. HR can train one under Model; it learns from the exits "
            "of the last year." if user.has_any_role(Role.HR) else
            "No attrition model has been trained yet; HR can train one."))]
        return RiskOverview(scope=risk_scope, model=None, kpis=[], distribution=[], departments=[], drivers=[],
                            alerts=alerts, actions=None, since=None, generated_at=utcnow())

    involuntary = {r.strip() for r in cfg.involuntary_reasons}
    in_scope = [s for e, s in ctx.scores.items() if e in scope.members]
    ratings = performance.latest_ratings(db)
    record_of = {r.id: r for r in ctx.records}
    actions = repo.actions(db, scope.members)
    open_by_person = defaultdict(list)
    for a in actions:
        if a.status == ActionStatus.PLANNED:
            open_by_person[a.employee_id].append(a)

    # ----- Past voluntary turnover of the scope (the planning forecast's view) -----
    year = kpis.last_months(today, 12)
    start, end = kpis.bounds(year[0])[0], kpis.bounds(year[-1])[1]
    scope_records = [r for r in ctx.records if r.id in scope.members or (
        r.department_id in scope.department_ids and not scope.manager_scope)]
    timeline = kpis.Timeline(scope_records)
    left = _voluntary_exits(scope_records, involuntary, start, end)
    average = sum(timeline.average(m) for m in year) / len(year)
    past_rate = kpis.rate(len(left), average)

    expected = sum(s.probability for s in in_scope)
    predicted_rate = kpis.rate(expected, len(in_scope))
    high = [s for s in in_scope if s.level == "high"]
    at_risk = [s for s in in_scope if s.level in ("high", "medium")]
    regretted = [s for s in high if ratings.get(s.employee_id, 0) >= cfg.high_performer_rating]
    previous_high = sum(1 for e in scope.members if ctx.previous_scores.get(e) and ctx.previous_scores[e].level == "high")
    target = settings.analytics.targets.turnover_rate

    # ----- Drivers: what the model learned, and how often each is the main reason in the scope -----
    main = Counter(_main_factor(s) for s in at_risk)
    drivers = [e.model_copy(update={"people": None if small else main.get(e.key, 0)}) for e in ctx.effects]

    # ----- KPI row -----
    run_out = _run_out(run, settings)
    kpi_list = [
        Kpi(key="expected_exits", label="Expected voluntary exits", value=None if small else round(expected, 1),
            note=f"next {run.horizon_months} months", previous=len(left), compared_to="last 12 months",
            better="down", suppressed=small),
        Kpi(key="predicted_rate", label="Predicted attrition", value=None if small else predicted_rate, unit="%",
            note="voluntary, a year", previous=past_rate, compared_to="last 12 months", better="down",
            target=target, status=None if small else kpis.status(predicted_rate, target), suppressed=small),
        Kpi(key="high_risk", label="High risk", value=None if small else len(high),
            note=None if small else f"{kpis.rate(len(high), len(in_scope)) or 0:g} % of people · {len(at_risk) - len(high)} medium",
            previous=previous_high if ctx.previous else None,
            compared_to=f"run of {ctx.previous.as_of:%d %b}" if ctx.previous else None, better="down", suppressed=small),
        Kpi(key="regretted", label="High performers at risk", value=None if small else len(regretted),
            note=f"rating {cfg.high_performer_rating}+ with a high risk", better="down", suppressed=small),
    ]
    planned = [a for a in actions if a.status == ActionStatus.PLANNED]
    overdue = [a for a in planned if a.due_date < today]
    kpi_list.append(Kpi(key="actions", label="Retention actions open", value=None if small else len(planned),
                        note=f"{len(overdue)} overdue" if overdue else "none overdue", suppressed=small))
    kpi_list.append(Kpi(key="auc", label="Model accuracy (AUC)", value=run.auc,
                        note=f"department rates: {run.baseline_auc}" if run.baseline_auc is not None else None,
                        previous=run.baseline_auc, compared_to="department exit rates", better="up"))

    # ----- Distribution -----
    distribution = [] if small else [
        Band(label=f"{lo}–{hi} %" if hi <= 100 else f"{lo} %+",
             count=sum(1 for s in in_scope if lo <= 100 * s.probability < hi)) for lo, hi in DISTRIBUTION]

    # ----- Departments -----
    rows = _department_rows(departments, scope, in_scope, ctx, involuntary, year, open_by_person, k, target)

    # ----- Actions summary -----
    without = [s for s in high if s.employee_id not in open_by_person]
    summary = ActionSummary(planned=len(planned), overdue=len(overdue),
                            done=sum(1 for a in actions if a.status == ActionStatus.DONE),
                            cancelled=sum(1 for a in actions if a.status == ActionStatus.CANCELLED),
                            high_risk_without_action=None if small else len(without))

    # ----- How the model did since the earlier run (live check) -----
    since = None
    base = ctx.previous if ctx.previous else (run if run.as_of < today else None)
    if base is not None and not scope.manager_scope:
        base_scores = ctx.previous_scores if ctx.previous else {s.employee_id: s for s in repo.scores(db, run.id)}
        scoped = {e: s for e, s in base_scores.items() if s.department_id in scope.department_ids}
        gone = [record_of[e] for e in scoped if e in record_of]
        gone = _voluntary_exits(gone, involuntary, base.as_of + timedelta(days=1), today)
        elapsed = max((today - base.as_of).days / 30.44, 0)
        if len(scoped) >= k:
            since = SinceRun(as_of=base.as_of, left=len(gone),
                             flagged=sum(1 for r in gone if scoped[r.id].level in ("high", "medium")),
                             expected=round(sum(1 - (1 - s.probability) ** (elapsed / base.horizon_months)
                                                for s in scoped.values()), 1))

    alerts = _alerts(db, settings, user, scope, run_out, rows, regretted, without, overdue, drivers, at_risk,
                     ctx, small, in_scope)
    return RiskOverview(scope=risk_scope, model=run_out, kpis=kpi_list, distribution=distribution,
                        departments=rows, drivers=drivers, alerts=alerts, actions=summary, since=since,
                        generated_at=utcnow())


def _tree_order(departments, ids: set[int]) -> list[tuple[object, int]]:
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


def _department_rows(departments, scope: _Scope, in_scope, ctx: _Context, involuntary, year, open_by_person, k,
                     target) -> list[DepartmentRisk]:
    record_of = {r.id: r for r in ctx.active}
    by_department = defaultdict(list)
    for s in in_scope:
        record = record_of.get(s.employee_id)
        by_department[record.department_id if record else s.department_id].append(s)
    history = defaultdict(list)
    for r in ctx.records:
        if r.id in scope.members or not scope.manager_scope:
            history[r.department_id].append(r)
    start, end = kpis.bounds(year[0])[0], kpis.bounds(year[-1])[1]
    labels = {f.key: f.label for f in ft.FEATURES}
    rows = []
    for d, depth in _tree_order(departments, scope.department_ids):
        people = by_department.get(d.id, [])
        if not people and not history.get(d.id):
            continue
        hidden = len(people) < k
        timeline = kpis.Timeline(history.get(d.id, []))
        average = sum(timeline.average(m) for m in year) / len(year)
        past = kpis.rate(len(_voluntary_exits(history.get(d.id, []), involuntary, start, end)), average)
        expected = sum(s.probability for s in people)
        rate = kpis.rate(expected, len(people))
        at_risk = [s for s in people if s.level in ("high", "medium")]
        main = Counter(_main_factor(s) for s in at_risk).most_common(1)
        row = DepartmentRisk(
            department_id=d.id, name=d.name, parent_id=d.parent_id, depth=depth, people=len(people),
            expected_exits=None if hidden else round(expected, 1), predicted_rate=None if hidden else rate,
            past_rate=past, high=None if hidden else sum(1 for s in people if s.level == "high"),
            medium=None if hidden else sum(1 for s in people if s.level == "medium"),
            main_factor=None if hidden or not main or main[0][0] is None else labels[main[0][0]],
            open_actions=None if hidden else sum(len(open_by_person.get(s.employee_id, [])) for s in people),
            suppressed=hidden,
        )
        if not hidden:
            if kpis.status(rate, target) in ("warning", "critical"):
                row.flags.append("rate")
            elif past is not None and rate is not None and rate >= past + 5 and rate >= 0.75 * target:
                row.flags.append("rising")
        rows.append(row)
    return rows


def _alerts(db, settings, user, scope: _Scope, run_out: ModelRunOut, rows, regretted, without, overdue, drivers,
            at_risk, ctx: _Context, small, in_scope) -> list[Alert]:
    cfg = settings.analytics.attrition
    target = settings.analytics.targets.turnover_rate
    alerts = []
    if run_out.stale:
        alerts.append(Alert(level="warning", indicator="Model", message=(
            f"The model was trained on {run_out.as_of:%d %b %Y}, {run_out.age_days} days ago: retrain it to include "
            "the latest exits, overtime and payroll.")))
    if run_out.note:
        alerts.append(Alert(level="warning", indicator="Model", message=run_out.note))
    if not small and regretted:
        missing = [s for s in regretted if s in without]
        if missing:
            alerts.append(Alert(level="critical", indicator="High performers", message=(
                f"{len(missing)} high performer{'s' if len(missing) > 1 else ''} (rating {cfg.high_performer_rating}+) "
                f"{'have' if len(missing) > 1 else 'has'} a high risk of leaving and no retention action yet.")))
    if not small and len(without) > len([s for s in regretted if s in without]):
        alerts.append(Alert(level="warning", indicator="Retention", message=(
            f"{len(without)} people with a high risk have no retention action planned.")))
    if overdue and not small:
        alerts.append(Alert(level="warning", indicator="Retention", message=(
            f"{len(overdue)} retention action{'s are' if len(overdue) > 1 else ' is'} overdue.")))
    # Critical positions: a holder or a successor at high risk threatens the succession plan.
    if not small:
        roles = _critical_roles(db, ctx.active)
        exposed = [(roles[s.employee_id], s) for s in in_scope if s.level == "high" and s.employee_id in roles]
        if exposed:
            if user.has_any_role(Role.HR) or scope.manager_scope:
                for (_role, sentence), _s in exposed[:3]:
                    alerts.append(Alert(level="critical", indicator="Succession",
                                        message=f"{sentence} has a high attrition risk."))
            else:
                alerts.append(Alert(level="critical", indicator="Succession", message=(
                    f"{len(exposed)} holder{'s' if len(exposed) > 1 else ''} or successor{'s' if len(exposed) > 1 else ''} "
                    "of critical positions have a high attrition risk.")))
    for r in rows if len(rows) > 1 else []:
        if "rate" in r.flags:
            level = kpis.status(r.predicted_rate, target)
            driver = f"; main factor: {r.main_factor.lower()}" if r.main_factor else ""
            alerts.append(Alert(level=level, indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: {r.predicted_rate:g} % of the people are expected to leave in the next "
                f"{run_out.horizon_months} months (target {target:g} %){driver}.")))
        elif "rising" in r.flags:
            alerts.append(Alert(level="warning", indicator=r.name, department_id=r.department_id, message=(
                f"{r.name}: the predicted attrition ({r.predicted_rate:g} %) is well above the last 12 months "
                f"({r.past_rate:g} %).")))
    if not small and at_risk:
        top = max((d for d in drivers if d.people), key=lambda d: d.people, default=None)
        if top is not None and top.people >= max(2, len(at_risk) // 4):
            alerts.append(Alert(level="info", indicator="Main factor", message=(
                f"{top.label} is the main factor for {top.people} of the {len(at_risk)} people at medium or high risk: "
                f"{ACTION_LABELS[ActionType(top.action)].lower()} would address it.")))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(alerts, key=lambda a: (order[a.level], a.department_id is not None))


# ====================================================================================
# Individual risks (FR-ANL-18)
# ====================================================================================

def _person_risk(score: AttritionScore, person, record, ctx: _Context, ratings, roles, open_action, show_pay,
                 cfg) -> PersonRisk:
    previous = ctx.previous_scores.get(score.employee_id)
    return PersonRisk(
        employee_id=score.employee_id, full_name=person.full_name, employee_no=person.employee_no,
        position_title=person.position_title, department_id=record.department_id if record else score.department_id,
        department_name=person.department_name,
        tenure_years=round((_today() - record.hire_date).days / 365.25, 1) if record else 0,
        probability=round(100 * score.probability, 1), level=score.level,
        previous_probability=round(100 * previous.probability, 1) if previous else None,
        factors=[f for f in _factors(score, ctx.means, show_pay) if f.contribution > 0.05][:3],
        high_performer=ratings.get(score.employee_id, 0) >= cfg.high_performer_rating,
        critical_role=roles[score.employee_id][0] if score.employee_id in roles else None, open_action=open_action,
    )


def people(db: Session, settings: Settings, user, department_id: int | None = None, level: str | None = None,
           q: str | None = None, page: int = 1, size: int = 20) -> PeoplePage:
    cfg = settings.analytics.attrition
    ctx = _context(db)
    scope = _scope(db, user, department_id, ctx.active, organization.list_departments(db))
    if not scope.visible:
        raise PermissionDenied("Individual risks are shown only to HR and to a person's direct manager")
    if ctx.run is None:
        return PeoplePage(items=[], total=0, page=page, size=size, scope_label=scope.label, leaving=0)
    visible = [s for e, s in ctx.scores.items() if e in scope.visible]
    if level:
        visible = [s for s in visible if s.level == level]
    directory = employees.directory(db, [s.employee_id for s in visible])
    if q:
        needle = fold(q)
        visible = [s for s in visible if needle in fold(directory[s.employee_id].full_name)
                   or needle in fold(directory[s.employee_id].employee_no or "")]
    visible.sort(key=lambda s: (-s.probability, directory[s.employee_id].full_name))
    total = len(visible)
    chunk = visible[(page - 1) * size: page * size]
    ratings = performance.latest_ratings(db)
    roles = _critical_roles(db, ctx.active)
    record_of = {r.id: r for r in ctx.active}
    actions = defaultdict(list)
    for a in repo.actions(db, [s.employee_id for s in chunk], ActionStatus.PLANNED):
        actions[a.employee_id].append(a)
    show_pay = user.has_any_role(Role.HR)
    items = []
    for s in chunk:
        person = directory[s.employee_id]
        first = actions.get(s.employee_id, [None])[0]
        items.append(_person_risk(s, person, record_of.get(s.employee_id), ctx, ratings, roles,
                                  _action_out(first, person, user, True) if first else None, show_pay, cfg))
    audit.record(db, "attrition.risks_viewed", user, "department" if department_id else None, department_id,
                 f"{scope.label}: {len(items)} people" + (f", level {level}" if level else ""))
    db.commit()
    leaving = sum(1 for e in ctx.leaving if e in scope.visible or (e in scope.members and scope.hr))
    return PeoplePage(items=items, total=total, page=page, size=size, scope_label=scope.label, leaving=leaving)


SUGGESTION_REASONS = {
    "first_year": "New joiners leave most often: check in on how the first year is going.",
    "tenure_years": "Ask what would make the next years worthwhile.",
    "overtime_hours": "Sustained overtime is the strongest workload signal; rebalance the work or add capacity.",
    "absence_days": "Rising sick and unexcused days can signal strain or disengagement.",
    "pay_vs_peers": "Pay is below people in the same position; review it against the market and peers.",
    "years_since_progress": "No raise or job change for a long time; discuss growth, a career path or training.",
    "rating": "A lower rating often comes with disengagement; agree on support and clear goals.",
    "team_exits": "Colleagues have left recently; talk about the team and the workload they left behind.",
}


def person(db: Session, settings: Settings, user, employee_id: int) -> PersonRiskDetail:
    cfg = settings.analytics.attrition
    employee = employees.get(db, employee_id)
    if not _can_see_person(db, user, employee):
        raise PermissionDenied("Individual risks are shown only to HR and to a person's direct manager")
    ctx = _context(db)
    score = ctx.scores.get(employee_id)
    if ctx.run is None or score is None:
        raise NotFound("No risk score for this person: they joined after the last model run, have resigned "
                       "or have left")
    person_ref = employees.directory(db, [employee_id])[employee_id]
    show_pay = user.has_any_role(Role.HR)
    record = next((r for r in ctx.active if r.id == employee_id), None)
    actions = repo.actions(db, [employee_id])
    outs = [_action_out(a, person_ref, user, True) for a in actions]
    open_action = next((o for o in outs if o.status == "planned"), None)
    base = _person_risk(score, person_ref, record, ctx, performance.latest_ratings(db), _critical_roles(db, ctx.active),
                        open_action, show_pay, cfg)
    all_factors = _factors(score, ctx.means, show_pay)
    suggestions, seen = [], set()
    for f in all_factors:
        if f.contribution <= 0.05 or len(suggestions) >= 3:
            break
        action = ActionType(ft.BY_KEY[f.key].action)
        if action in seen:
            continue
        seen.add(action)
        suggestions.append(Suggestion(action_type=action, label=ACTION_LABELS[action], reason=SUGGESTION_REASONS[f.key]))
    if score.level != "low" and ActionType.STAY_INTERVIEW not in seen:
        suggestions.append(Suggestion(action_type=ActionType.STAY_INTERVIEW, label=ACTION_LABELS[ActionType.STAY_INTERVIEW],
                                      reason="Ask what keeps them and what might make them leave, before they decide."))
    history = [ScorePoint(as_of=run.as_of, probability=round(100 * s.probability, 1), level=s.level)
               for s, run in repo.scores_of(db, employee_id)]
    audit.record(db, "attrition.risk_viewed", user, "employee", employee_id, f"{round(100 * score.probability)} %")
    db.commit()
    return PersonRiskDetail(**base.model_dump(), all_factors=all_factors, suggestions=suggestions, history=history,
                            actions=outs, model_as_of=ctx.run.as_of, horizon_months=ctx.run.horizon_months)


# ====================================================================================
# Retention actions (FR-ANL-19)
# ====================================================================================

def list_actions(db: Session, user, status: str | None = None) -> list[ActionOut]:
    if user.has_any_role(Role.HR):
        actions = repo.actions(db, None, status)
    else:
        me = employees.viewer_record(db, user)
        if me is None or not user.has_any_role(Role.MANAGER):
            raise PermissionDenied("Retention actions are for HR and managers")
        reports = [e.id for e in employees.direct_reports(db, me)]
        actions = repo.actions(db, reports, status)
    actions = [a for a in actions if a.employee_id != _own_id(db, user)]
    people_ = employees.directory(db, {a.employee_id for a in actions})
    order = {"planned": 0, "done": 1, "cancelled": 2}
    actions.sort(key=lambda a: (order.get(a.status, 3), a.due_date))
    return [_action_out(a, people_.get(a.employee_id), user, True) for a in actions]


def _own_id(db: Session, user) -> int | None:
    me = employees.viewer_record(db, user)
    return me.id if me else None


def plan_action(db: Session, user, data: ActionIn) -> ActionOut:
    employee = employees.get(db, data.employee_id)
    if not _can_see_person(db, user, employee):
        raise PermissionDenied("Only HR or the person's direct manager plans retention actions")
    if not employee.is_active:
        raise Conflict("The person has left the company")
    if data.due_date < _today():
        raise ValidationFailed("The due date cannot be in the past")
    run = repo.active_run(db)
    score = next((s for s in repo.scores(db, run.id) if s.employee_id == employee.id), None) if run else None
    action = repo.add(db, RetentionAction(employee_id=employee.id, action_type=data.action_type, note=data.note,
                                          due_date=data.due_date, status=ActionStatus.PLANNED,
                                          risk=score.probability if score else None, created_by_id=user.id,
                                          created_by_name=user.full_name))
    audit.record(db, "retention_action.planned", user, "employee", employee.id, ACTION_LABELS[data.action_type])
    manager_user_id = employee.manager.user_id if employee.manager else None
    bus.publish("retention_action.planned", db=db, actor=user, employee_name=employee.full_name,
                action_label=ACTION_LABELS[data.action_type], due_date=data.due_date,
                planned_by_hr=user.has_any_role(Role.HR), planner_user_id=user.id, manager_user_id=manager_user_id)
    db.commit()
    return _action_out(action, employees.directory(db, [employee.id])[employee.id], user, True)


def update_action(db: Session, user, action_id: int, data: ActionUpdate) -> ActionOut:
    action = repo.get_action(db, action_id)
    if action is None:
        raise NotFound("Retention action not found")
    employee = employees.get(db, action.employee_id)
    if not _can_see_person(db, user, employee):
        raise PermissionDenied("Only HR or the person's direct manager changes retention actions")
    if action.status != ActionStatus.PLANNED:
        raise Conflict("Only a planned action can be changed")
    if data.due_date is not None:
        if data.due_date < _today():
            raise ValidationFailed("The due date cannot be in the past")
        action.due_date = data.due_date
    if data.note is not None:
        action.note = data.note.strip() or None
    if data.outcome is not None:
        action.outcome = data.outcome.strip() or None
    if data.status and data.status != ActionStatus.PLANNED:
        action.status = data.status
        action.completed_at = utcnow()
    audit.record(db, f"retention_action.{action.status}", user, "employee", employee.id,
                 ACTION_LABELS.get(action.action_type, action.action_type))
    db.commit()
    return _action_out(action, employees.directory(db, [employee.id])[employee.id], user, True)


# ====================================================================================
# Export
# ====================================================================================

def _cell(value) -> str:
    return "" if value is None else str(value)


def overview_csv(db: Session, settings: Settings, user, department_id: int | None = None) -> tuple[str, str]:
    """The aggregated risk by department, the indicators and the model's drivers. No names. Audited."""
    if not user.has_any_role(*SEE_ALL):
        raise PermissionDenied("The export is for HR and executives")
    data = overview(db, settings, user, department_id)
    out = io.StringIO()
    writer = csv.writer(out)
    as_of = data.model.as_of.isoformat() if data.model else ""
    writer.writerow(["Attrition risk", data.scope.label, "model as of", as_of])
    writer.writerow([])
    writer.writerow(["indicator", "value", "unit", "note", "previous", "compared_to"])
    for k in data.kpis:
        writer.writerow([k.label, "hidden" if k.suppressed else _cell(k.value), k.unit, _cell(k.note),
                         _cell(k.previous), _cell(k.compared_to)])
    writer.writerow([])
    columns = ["name", "people", "expected_exits", "predicted_rate", "past_rate", "high", "medium", "main_factor",
               "open_actions"]
    writer.writerow(["department", *columns[1:]])
    for row in data.departments:
        writer.writerow([_cell(getattr(row, c)) for c in columns])
    writer.writerow([])
    writer.writerow(["factor", "odds ratio", "for", "direction"])
    for d in data.drivers:
        writer.writerow([d.label, d.odds_ratio, d.step_label, d.direction])
    audit.record(db, "analytics.attrition_exported", user, "department" if department_id else None, department_id,
                 data.scope.label)
    db.commit()
    return f"attrition-risk-{_today().isoformat()}.csv", out.getvalue()
