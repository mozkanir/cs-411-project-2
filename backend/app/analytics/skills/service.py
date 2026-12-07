"""Skills and talent intelligence (feature 3.2.4, FR-ANL-21…26).

The analysis is calculated from live data on every request and keeps no copy (AD-15, AD-22): the
competency catalog, the required levels of positions and the assessed levels of people come from
``talent.competencies`` (the shared catalog, AD-12), open trainings and their participants from
``talent.learning``, ratings, potential, career paths and successors from ``talent.performance`` and
``talent.career``, open requisitions and internal jobs from ``talent.recruitment``, and attrition risk
levels from ``analytics.attrition`` (3.2.3). The formulas are the pure functions in ``matching.py``:

    gather → scope → fit every person to their role → aggregate per competency and department
           → protect small groups → match people with roles → recommend development → compare with targets

Only skill targets and role suggestions are stored (AD-23): they are decisions with an owner.

Who sees what (AD-17, AD-21, NFR-PRV-08, NFR-PRV-10):
- HR and executives see the aggregates of the company or a department, managers of their own
  organization. Figures of groups under ``min_group_size`` assessed people are hidden.
- Names (matches, a person's opportunities, the experts of a competency) are shown to HR for everyone in
  the scope and to a manager for their direct reports; never to executives, never one's own record.
- An attrition risk level appears next to a name only for HR. Age and gender are never used.
- Viewing names and exporting are audited. A match is a suggestion for a person to decide on: HR or the
  manager may suggest a role, the employee decides whether to apply (human oversight).
"""

import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.analytics.attrition import service as attrition
from app.analytics.dashboard import kpis
from app.analytics.dashboard.schemas import Alert, Kpi
from app.analytics.skills import matching as mt
from app.analytics.skills import repository as repo
from app.analytics.skills.models import RoleSuggestion, SkillTarget
from app.analytics.skills.schemas import (
    CompetencyDepartment,
    CompetencyDetail,
    CompetencyRow,
    DataQuality,
    DepartmentSkills,
    GapItem,
    HeatCell,
    HeatColumn,
    Heatmap,
    HeatRow,
    LevelCount,
    Match,
    PersonChip,
    PersonSkills,
    Recommendation,
    Requirement,
    RoleBench,
    RoleFit,
    RoleMatches,
    SkillScope,
    SkillsOverview,
    Strength,
    SuggestionIn,
    SuggestionOut,
    TargetIn,
    TargetOut,
    TrainingImpact,
    TrainingOption,
)
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.talent.career import service as career
from app.talent.competencies import service as competencies
from app.talent.learning import service as learning
from app.talent.performance import service as performance
from app.talent.recruitment import service as recruitment

SEE_ALL = (Role.HR, Role.EXECUTIVE)
READINESS = {"ready_now": "ready now", "one_to_two_years": "ready in 1–2 years",
             "three_plus_years": "ready in 3+ years"}
SUGGESTION_DAYS = 90  # the same role is not suggested to the same person again within this period
TARGET_ORDER = {"overdue": 0, "behind": 1, "on_track": 2, "met": 3}


def _today() -> date:
    return date.today()


def _employed_on(record, day: date) -> bool:
    return record.hire_date <= day and (record.termination_date is None or record.termination_date > day)


# ====================================================================================
# Gathering (bulk service calls, AD-15)
# ====================================================================================

@dataclass
class _Data:
    today: date
    catalog: dict                 # {competency_id: Competency}
    required: dict[int, dict]     # {position_id: {competency_id: level}}
    levels: dict[int, dict]       # {employee_id: {competency_id: level}}
    assessed_on: dict[int, date]
    active: list                  # WorkforceRecord of everyone employed today
    record_of: dict[int, object]
    departments: list
    department_name: dict[int, str]
    programs: list                # learning.ProgramFact of open programs
    risk: dict[int, str] | None   # attrition levels; None without an active model

    def staying(self, ids) -> list[int]:
        """People who have not resigned (no termination date)."""
        return [e for e in ids if not self.record_of[e].termination_date]

    def pair(self, employee_id: int) -> tuple[dict, dict]:
        return self.required.get(self.record_of[employee_id].position_id, {}), self.levels.get(employee_id, {})


def _gather(db: Session) -> _Data:
    today = _today()
    active = [r for r in employees.workforce(db, today, today) if _employed_on(r, today)]
    departments = organization.list_departments(db)
    risk = attrition.current_levels(db)
    return _Data(today=today, catalog=competencies.names(db), required=competencies.all_required_levels(db),
                 levels=competencies.all_employee_levels(db), assessed_on=competencies.assessed_on(db),
                 active=active, record_of={r.id: r for r in active}, departments=departments,
                 department_name={d.id: d.name for d in departments}, programs=learning.program_facts(db),
                 risk=risk)


# ====================================================================================
# Scope and privacy (AD-17, AD-21, NFR-PRV-10)
# ====================================================================================

@dataclass
class _Scope:
    label: str
    department_id: int | None
    manager_scope: bool
    members: set[int]          # people employed today in the scope (aggregates)
    department_ids: set[int]
    visible: set[int]          # people whose name and levels the viewer may see
    hr: bool
    me: int | None
    company: bool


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


def _scope(db: Session, user, department_id: int | None, d: _Data) -> _Scope:
    department = organization.get_department(db, department_id) if department_id else None
    me = employees.viewer_record(db, user)
    me_id = me.id if me else None
    hr = user.has_any_role(Role.HR)
    if user.has_any_role(*SEE_ALL):
        if department is None:
            ids, label = {x.id for x in d.departments}, "Whole company"
        else:
            ids = kpis.subtree(d.departments, department.id)
            label = department.name + (" with sub-departments" if len(ids) > 1 else "")
        members = {r.id for r in d.active if r.department_id in ids}
        return _Scope(label, department_id, False, members, ids, (members - {me_id}) if hr else set(), hr, me_id,
                      department is None)
    if me is None or not user.has_any_role(Role.MANAGER):
        raise PermissionDenied("Skills intelligence is for HR, executives and managers")
    tree = _reports(d.active, me.id)
    if not tree:
        raise PermissionDenied("Nobody reports to you yet, so there is no team to analyse")
    label = "Your organization"
    if department is not None:
        ids = kpis.subtree(d.departments, department.id)
        tree = [r for r in tree if r.department_id in ids]
        label += f" in {department.name}"
    direct = {r.id for r in d.active if r.manager_id == me.id}
    members = {r.id for r in tree}
    return _Scope(label, department_id, True, members, {r.department_id for r in tree}, direct & members, False,
                  me_id, False)


def _can_see_person(db: Session, user, employee) -> bool:
    if employee.user_id == user.id:
        return False
    if user.has_any_role(Role.HR):
        return True
    me = employees.viewer_record(db, user)
    return me is not None and employee.manager_id == me.id


def _tree_order(departments, ids: set[int]) -> list[tuple[object, int]]:
    children = defaultdict(list)
    for x in departments:
        children[x.parent_id].append(x)
    ordered = []

    def visit(parent_id, depth):
        for x in sorted(children[parent_id], key=lambda y: y.name):
            if x.id in ids:
                ordered.append((x, depth))
                visit(x.id, depth + 1)
            else:
                visit(x.id, depth)

    visit(None, 0)
    return ordered


# ====================================================================================
# Shared pieces
# ====================================================================================

def _programs_for(d: _Data) -> dict[int, list]:
    out = defaultdict(list)
    for p in d.programs:
        for c in p.levels:
            out[c].append(p)
    return out


def _seats_left(p) -> int | None:
    return max(p.capacity - p.seats_taken, 0) if p.capacity is not None else None


def _develops(p, d: _Data) -> list[str]:
    return [f"{d.catalog[c].name} → {lvl}" for c, lvl in sorted(p.levels.items(), key=lambda x: d.catalog[x[0]].name)]


def _training_impact(p, d: _Data, people: list[int], hidden: bool) -> TrainingImpact:
    enrolled = set(p.requested) | set(p.approved)
    gap_levels, helped = mt.training_impact(p.levels, (d.pair(e) for e in people if e not in enrolled))
    return TrainingImpact(program_id=p.program_id, title=p.title, start_date=p.start_date, seats_left=_seats_left(p),
                          develops=_develops(p, d), gap_levels=None if hidden else gap_levels,
                          people=None if hidden else helped,
                          enrolled=None if hidden else sum(1 for e in people if e in enrolled))


def _experts_at_risk(d: _Data, people: list[int], competency_id: int, expert_level: int) -> int | None:
    if d.risk is None:
        return None
    return sum(1 for e in people if d.levels.get(e, {}).get(competency_id, 0) >= expert_level
               and d.risk.get(e) == "high")


def _in_training(d: _Data, people: list[int], competency_id: int, programs: list) -> int:
    enrolled = {e for p in programs for e in (*p.requested, *p.approved)}
    return sum(1 for e in people if e in enrolled
               and d.levels.get(e, {}).get(competency_id, 0) < d.pair(e)[0].get(competency_id, 0))


# ====================================================================================
# Skill targets (FR-ANL-25)
# ====================================================================================

def _target_out(t: SkillTarget, d: _Data, can_edit: bool) -> TargetOut:
    ids = kpis.subtree(d.departments, t.department_id) if t.department_id else None
    population = d.staying([r.id for r in d.active if ids is None or r.department_id in ids])
    reaching = {e for p in d.programs if p.levels.get(t.competency_id, 0) >= t.level
                for e in (*p.requested, *p.approved)}
    have, training, close = mt.target_progress(d.levels, population, t.competency_id, t.level, reaching)
    return TargetOut(
        id=t.id, competency_id=t.competency_id, competency_name=d.catalog[t.competency_id].name, level=t.level,
        people_needed=t.people_needed, due_date=t.due_date, department_id=t.department_id,
        department_name=d.department_name.get(t.department_id, "") if t.department_id else "Whole company",
        note=t.note, created_by_name=t.created_by_name, created_at=t.created_at, have=have, in_training=training,
        close=close, remaining=max(t.people_needed - have - training, 0),
        progress=round(min(100.0, 100 * have / t.people_needed), 1),
        status=mt.target_status(have, training, t.people_needed, t.due_date, d.today), can_edit=can_edit)


def _targets_in_scope(db: Session, d: _Data, scope: _Scope, user) -> list[TargetOut]:
    can_edit = user.has_any_role(*SEE_ALL)
    out = [_target_out(t, d, can_edit) for t in repo.targets(db)
           if t.department_id is None or t.department_id in scope.department_ids]
    return sorted(out, key=lambda t: (TARGET_ORDER[t.status], t.due_date))


def list_targets(db: Session, user) -> list[TargetOut]:
    d = _gather(db)
    can_edit = user.has_any_role(*SEE_ALL)
    out = [_target_out(t, d, can_edit) for t in repo.targets(db)]
    return sorted(out, key=lambda t: (TARGET_ORDER[t.status], t.due_date))


def _check_target(db: Session, data: TargetIn, exclude_id: int | None = None) -> None:
    competencies.get(db, data.competency_id)  # 404 for an unknown competency
    if data.department_id is not None:
        organization.get_department(db, data.department_id)
    existing = repo.find_target(db, data.competency_id, data.level, data.department_id)
    if existing and existing.id != exclude_id:
        raise Conflict("There is already a target for this competency, level and department: change that one")


def create_target(db: Session, user, data: TargetIn) -> TargetOut:
    _check_target(db, data)
    if data.due_date <= _today():
        raise ValidationFailed("The due date must be in the future")
    target = repo.add(db, SkillTarget(**data.model_dump(), created_by_name=user.full_name))
    audit.record(db, "skill_target.created", user, "skill_target", target.id, _target_text(db, target))
    db.commit()
    return _target_out(target, _gather(db), True)


def update_target(db: Session, user, target_id: int, data: TargetIn) -> TargetOut:
    target = _get_target(db, target_id)
    _check_target(db, data, target.id)
    for field, value in data.model_dump().items():
        setattr(target, field, value)
    audit.record(db, "skill_target.updated", user, "skill_target", target.id, _target_text(db, target))
    db.commit()
    return _target_out(target, _gather(db), True)


def delete_target(db: Session, user, target_id: int) -> None:
    target = _get_target(db, target_id)
    audit.record(db, "skill_target.deleted", user, "skill_target", target.id, _target_text(db, target))
    repo.delete(db, target)
    db.commit()


def _get_target(db: Session, target_id: int) -> SkillTarget:
    target = repo.get_target(db, target_id)
    if target is None:
        raise NotFound("Skill target not found")
    return target


def _target_text(db: Session, t: SkillTarget) -> str:
    return f"{competencies.get(db, t.competency_id).name} level {t.level}+: {t.people_needed} people by {t.due_date}"


# ====================================================================================
# Overview (FR-ANL-21, FR-ANL-22)
# ====================================================================================

def overview(db: Session, settings: Settings, user, department_id: int | None = None) -> SkillsOverview:
    cfg = settings.analytics.skills
    k = settings.analytics.min_group_size
    d = _gather(db)
    scope = _scope(db, user, department_id, d)
    members = sorted(scope.members)
    assessed = [e for e in members if d.levels.get(e)]
    small = len(assessed) < k
    fits = {e: mt.fit(*d.pair(e)) for e in assessed}
    stats = mt.competency_stats((d.pair(e) for e in assessed), cfg.expert_level)
    programs_for = _programs_for(d)
    targets = _targets_in_scope(db, d, scope, user)
    target_by_competency = {}
    for t in targets:
        target_by_competency.setdefault(t.competency_id, t)

    # ----- Data the figures rest on -----
    stale_before = d.today - timedelta(days=round(30.44 * cfg.stale_months))
    dates = [d.assessed_on[e] for e in assessed if e in d.assessed_on]
    data = DataQuality(people=len(members), assessed=len(assessed), assessed_rate=kpis.rate(len(assessed), len(members)),
                       stale=sum(1 for x in dates if x < stale_before), stale_months=cfg.stale_months,
                       competencies=len(d.catalog), positions_with_requirements=len(d.required),
                       last_assessed=max(dates) if dates else None)

    # ----- Competencies -----
    needed_ids = sorted((c for c, s in stats.items() if s.needed), key=lambda c: (d.catalog[c].category, d.catalog[c].name))
    rows = [_competency_row(c, stats.get(c, mt.CompetencyStats()), d, assessed, programs_for.get(c, []),
                            target_by_competency.get(c), cfg, k, small)
            for c in dict.fromkeys([*needed_ids, *target_by_competency])]
    rows.sort(key=lambda r: (r.suppressed, -(r.gap_levels or 0), r.name))

    # ----- KPI row -----
    average, fully, gap_people, gap_levels = mt.readiness_summary(list(fits.values()))
    rated = sum(1 for f in fits.values() if f.total)
    short = [r for r in rows if "shortage" in r.flags]
    thin = [r for r in rows if "thin_bench" in r.flags]
    scarce = {c for c in needed_ids if mt.scarce(stats[c], cfg.min_experts)}
    scarce_experts = {e for e in assessed for c, lvl in d.levels[e].items() if lvl >= cfg.expert_level and c in scarce}
    at_risk = None if d.risk is None else sum(1 for e in scarce_experts if d.risk.get(e) == "high")
    open_targets = [t for t in targets if t.status != "met"]
    good_targets = sum(1 for t in targets if t.status in ("met", "on_track"))
    readiness_status = None if average is None else (
        "ok" if average >= cfg.target_readiness else "warning" if average >= cfg.target_readiness - 10 else "critical")
    kpi_list = [
        Kpi(key="readiness", label="Role readiness", value=None if small else average, unit="%",
            note=None if small else f"{kpis.rate(fully, rated) or 0:g} % fully skilled for their role",
            target=cfg.target_readiness, status=None if small else readiness_status, better="up", suppressed=small),
        Kpi(key="gap_people", label="People with skill gaps", value=None if small else gap_people,
            note=None if small else f"{gap_levels} missing levels in all", better="down", suppressed=small),
        Kpi(key="shortages", label="Short skills", value=None if small else len(short),
            note=None if small else (", ".join(r.name for r in short[:2]) or f"all above {cfg.shortage_coverage:g} % coverage"),
            better="down", status=None if small else ("ok" if not short else "warning" if len(short) <= 2 else "critical"),
            suppressed=small),
        Kpi(key="thin_bench", label="Thin bench", value=None if small else len(thin),
            note=f"needed skills with under {cfg.min_experts} experts (level {cfg.expert_level}+)", better="down",
            suppressed=small),
        Kpi(key="experts_at_risk", label="Scarce experts at risk", value=None if small else at_risk,
            note=(f"high attrition risk · {len(scarce_experts)} experts in {len(scarce)} scarce skills"
                  if d.risk is not None else "no attrition model yet"),
            better="down", status=None if small or at_risk is None else ("ok" if at_risk == 0 else "warning"),
            suppressed=small),
        Kpi(key="targets", label="Skill targets on track", value=good_targets if targets else None,
            note=f"of {len(targets)} · {sum(1 for t in targets if t.status in ('behind', 'overdue'))} behind"
            if targets else "no targets set",
            status=None if not targets else "critical" if any(t.status == "overdue" for t in targets)
            else "warning" if open_targets and any(t.status == "behind" for t in targets) else "ok", better="up"),
    ]

    heatmap = _heatmap(d, scope, assessed, needed_ids, cfg, k)
    departments = _department_rows(d, scope, assessed, fits, cfg, k)
    trainings = sorted((_training_impact(p, d, assessed, small) for p in d.programs),
                       key=lambda t: (-(t.gap_levels or 0), t.title))
    benches = _benches(db, d, cfg, only_open=True, department_ids=None if scope.company else scope.department_ids) \
        if user.has_any_role(*SEE_ALL) and not scope.manager_scope else []
    recommendations = _recommendations(d, rows, trainings, targets, benches, data, cfg, small)
    alerts = _alerts(rows, departments, targets, data, cfg, len(rows) > 1)
    risk_scope = SkillScope(label=scope.label, department_id=department_id, manager_scope=scope.manager_scope,
                            employees=len(members), min_group_size=k, can_see_people=bool(scope.visible),
                            can_manage_targets=user.has_any_role(*SEE_ALL),
                            can_see_roles=user.has_any_role(*SEE_ALL))
    return SkillsOverview(scope=risk_scope, data=data, kpis=kpi_list, heatmap=heatmap, competencies=rows,
                          departments=departments, trainings=trainings, recommendations=recommendations,
                          targets=targets, alerts=alerts, risk_model=d.risk is not None, generated_at=utcnow())


def _competency_row(c: int, s: mt.CompetencyStats, d: _Data, people: list[int], programs: list, target, cfg, k: int,
                    small: bool) -> CompetencyRow:
    hidden = small or s.needed < k
    at_risk = None if small else _experts_at_risk(d, people, c, cfg.expert_level)
    row = CompetencyRow(
        competency_id=c, name=d.catalog[c].name, category=d.catalog[c].category, needed=s.needed,
        met=None if hidden else s.met, coverage=None if hidden else s.coverage(),
        gap_people=None if hidden else s.gap_people, gap_levels=None if hidden else s.gap_levels,
        average=None if hidden else s.average(), required_average=s.required_average(),
        experts=None if small else s.experts, experts_at_risk=at_risk, trainings=[p.title for p in programs],
        in_training=None if hidden else _in_training(d, people, c, programs),
        target=target.status if target else None, suppressed=hidden)
    if not hidden and mt.is_short(s, cfg.shortage_coverage):
        row.flags.append("shortage")
    if not small and mt.thin_bench(s, cfg.min_experts):
        row.flags.append("thin_bench")
    if at_risk and mt.scarce(s, cfg.min_experts):
        row.flags.append("experts_at_risk")
    if not hidden and s.gap_people and not programs:
        row.flags.append("no_training")
    if target and target.status in ("behind", "overdue"):
        row.flags.append("target_behind")
    return row


def _heatmap(d: _Data, scope: _Scope, assessed: list[int], columns: list[int], cfg, k: int) -> Heatmap:
    by_department = defaultdict(list)
    for e in assessed:
        by_department[d.record_of[e].department_id].append(e)
    rows = []
    for dep, depth in _tree_order(d.departments, scope.department_ids):
        people = by_department.get(dep.id, [])
        if not people:
            continue
        stats = mt.competency_stats((d.pair(e) for e in people), cfg.expert_level)
        cells = []
        for c in columns:
            s = stats.get(c)
            if s is None or not s.needed:
                cells.append(None)
                continue
            hidden = s.needed < k
            cells.append(HeatCell(needed=s.needed, met=None if hidden else s.met,
                                  coverage=None if hidden else s.coverage(),
                                  gap_levels=None if hidden else s.gap_levels, suppressed=hidden))
        rows.append(HeatRow(department_id=dep.id, name=dep.name, depth=depth, people=len(people), cells=cells))
    return Heatmap(columns=[HeatColumn(competency_id=c, name=d.catalog[c].name, category=d.catalog[c].category)
                            for c in columns], rows=rows)


def _department_rows(d: _Data, scope: _Scope, assessed: list[int], fits, cfg, k: int) -> list[DepartmentSkills]:
    people_of = defaultdict(list)
    for e in scope.members:
        people_of[d.record_of[e].department_id].append(e)
    assessed_set = set(assessed)
    out = []
    for dep, depth in _tree_order(d.departments, scope.department_ids):
        people = people_of.get(dep.id, [])
        if not people:
            continue
        rated = [e for e in people if e in assessed_set]
        hidden = len(rated) < k
        average, fully, gap_people, gap_levels = mt.readiness_summary([fits[e] for e in rated])
        with_req = sum(1 for e in rated if fits[e].total)
        missing = Counter()
        for e in rated:
            for c, (need, held) in fits[e].gaps.items():
                missing[c] += need - held
        row = DepartmentSkills(
            department_id=dep.id, name=dep.name, parent_id=dep.parent_id, depth=depth, people=len(people),
            assessed=len(rated), readiness=None if hidden else average,
            fully_ready=None if hidden else kpis.rate(fully, with_req), gap_people=None if hidden else gap_people,
            gap_levels=None if hidden else gap_levels,
            top_gap=None if hidden or not missing else d.catalog[missing.most_common(1)[0][0]].name, suppressed=hidden)
        if not hidden and average is not None and average < cfg.target_readiness:
            row.flags.append("below_target")
        out.append(row)
    return out


def _recommendations(d: _Data, rows, trainings, targets, benches, data: DataQuality, cfg, small: bool) -> list[Recommendation]:
    out: list[Recommendation] = []
    if not small:
        for t in [t for t in trainings if t.gap_levels and t.people][:3]:
            seats = f"; {t.seats_left} seats left" if t.seats_left is not None else ""
            out.append(Recommendation(kind="training", title=f"Fill “{t.title}”", program_id=t.program_id,
                                      impact=t.gap_levels, text=(
                f"It would close {t.gap_levels} missing levels for {t.people} people who need "
                f"{', '.join(x.split(' → ')[0] for x in t.develops)} in their role{seats}.")))
        for r in sorted((r for r in rows if "no_training" in r.flags and (r.gap_levels or 0) > 0),
                        key=lambda r: (not {"shortage", "thin_bench"} & set(r.flags), -(r.gap_levels or 0)))[:3]:
            bench = (f" Only {r.experts or 'no'} expert{'' if r.experts == 1 else 's'} could teach it."
                     if "thin_bench" in r.flags else "")
            out.append(Recommendation(kind="new_program", title=f"Create a training for {r.name}",
                                      competency_id=r.competency_id, impact=r.gap_levels, text=(
                f"{_people(r.gap_people)} below the {r.name} level their role needs ({r.gap_levels} "
                f"level{'' if r.gap_levels == 1 else 's'} in all) and no open training develops it.{bench}")))
        for r in sorted((r for r in rows if "shortage" in r.flags and (r.experts or 0) > 0),
                        key=lambda r: -(r.gap_people or 0))[:2]:
            out.append(Recommendation(kind="mentoring", title=f"Mentoring in {r.name}", competency_id=r.competency_id,
                                      impact=r.gap_people, text=(
                f"{r.experts} expert{'s' if r.experts > 1 else ''} (level {cfg.expert_level}+) could coach the "
                f"{r.gap_people} colleagues below the level, alongside a training.")))
    recruiting = sorted((b for b in benches if b.ready_now and b.requisition_seats),
                        key=lambda b: (b.internal_posting_id is None, -b.ready_now))
    for b in recruiting[:2]:
        seats = b.requisition_seats
        job = " The internal job is open." if b.internal_posting_id else ""
        out.append(Recommendation(kind="internal", title=f"Fill {b.title} from inside", position_id=b.position_id,
                                  impact=b.ready_now, text=(
            f"{b.ready_now} {'person is' if b.ready_now == 1 else 'people are'} ready now for the {seats} requested "
            f"seat{'s' if seats > 1 else ''} ({b.ready_soon} more ready soon): consider an internal move before "
            f"hiring.{job}")))
    for b in sorted((b for b in benches if b.without_ready_successor and b.ready_now), key=lambda b: -b.ready_now)[:1]:
        out.append(Recommendation(kind="internal", title=f"Name a ready successor for {b.title}",
                                  position_id=b.position_id, impact=b.ready_now, text=(
            f"{b.title} is critical and has no successor who is ready now, yet {b.ready_now} "
            f"{'person has' if b.ready_now == 1 else 'people have'} the required skill levels.")))
    for t in [t for t in targets if t.status in ("behind", "overdue") and t.remaining > t.close]:
        out.append(Recommendation(kind="hire", title=f"Hire for {t.competency_name} level {t.level}+",
                                  competency_id=t.competency_id, impact=t.remaining - t.close, text=(
            f"{t.remaining} more people are needed by {t.due_date:%d %b %Y} ({t.department_name.lower() if t.department_id is None else t.department_name}); "
            f"only {t.close} {'is' if t.close == 1 else 'are'} one level away. Develop them and recruit the rest.")))
    unassessed = data.people - data.assessed
    if unassessed or data.stale:
        parts = ([f"{unassessed} {'person has' if unassessed == 1 else 'people have'} no assessment"] if unassessed else []) \
            + ([f"{data.stale} {'assessment is' if data.stale == 1 else 'assessments are'} older than "
                f"{data.stale_months} months"] if data.stale else [])
        out.append(Recommendation(kind="assess", title="Update skill assessments", impact=unassessed + data.stale,
                                  text=f"{' and '.join(parts)}: managers should assess their direct reports."))
    return out


def _people(n: int) -> str:
    return f"{n} {'person is' if n == 1 else 'people are'}"


def _alerts(rows, departments, targets, data: DataQuality, cfg, many: bool) -> list[Alert]:
    alerts = []
    for t in targets:
        if t.status == "overdue":
            alerts.append(Alert(level="critical", indicator="Skill target", message=(
                f"{t.competency_name} level {t.level}+ ({t.department_name}): {t.have} of {t.people_needed} people, "
                f"due {t.due_date:%d %b %Y} has passed.")))
        elif t.status == "behind":
            alerts.append(Alert(level="warning", indicator="Skill target", message=(
                f"{t.competency_name} level {t.level}+ ({t.department_name}): {t.have} of {t.people_needed} people "
                f"today and {t.in_training} in training; {t.remaining} more needed by {t.due_date:%d %b %Y}.")))
    for r in sorted((r for r in rows if "experts_at_risk" in r.flags), key=lambda r: -(r.experts_at_risk or 0))[:3]:
        left = (r.experts or 0) - (r.experts_at_risk or 0)
        alerts.append(Alert(level="critical" if left < cfg.min_experts else "warning", indicator="Experts at risk",
                            message=(f"{r.name}: the only expert has a high attrition risk." if r.experts == 1 else
                                     f"{r.name}: {r.experts_at_risk} of the {r.experts} experts "
                                     f"{'has' if r.experts_at_risk == 1 else 'have'} a high attrition risk; "
                                     f"{left} would remain.")))
    for r in sorted((r for r in rows if "shortage" in r.flags), key=lambda r: -(r.gap_levels or 0))[:4]:
        alerts.append(Alert(level="critical" if (r.coverage or 0) < cfg.shortage_coverage - 25 else "warning",
                            indicator=r.name, message=(
            f"{r.name}: {r.coverage:g} % of the {r.needed} people who need it reach the required level "
            f"(aim {cfg.shortage_coverage:g} %); {r.gap_levels} levels missing"
            + ("; no open training develops it." if "no_training" in r.flags else "."))))
    for r in [r for r in rows if "thin_bench" in r.flags and "experts_at_risk" not in r.flags][:3]:
        experts = r.experts or 0
        alerts.append(Alert(level="warning", indicator="Thin bench", message=(
            f"{r.name}: {'no expert' if not experts else 'only one expert' if experts == 1 else f'only {experts} experts'} "
            f"(level {cfg.expert_level}+) for {r.needed} people who need it.")))
    if many:
        for x in [x for x in departments if "below_target" in x.flags][:4]:
            alerts.append(Alert(level="warning", indicator=x.name, department_id=x.department_id, message=(
                f"{x.name}: role readiness {x.readiness:g} % (aim {cfg.target_readiness:g} %); "
                f"largest gap: {x.top_gap}.")))
    if data.assessed_rate is not None and data.assessed_rate < 90:
        alerts.append(Alert(level="info", indicator="Assessments", message=(
            f"Only {data.assessed_rate:g} % of the people have assessed skills; the figures cover them only.")))
    if data.stale:
        alerts.append(Alert(level="info", indicator="Assessments", message=(
            f"{data.stale} assessments are older than {data.stale_months} months.")))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(alerts, key=lambda a: (order[a.level], a.department_id is not None))


# ====================================================================================
# Competency detail
# ====================================================================================

def competency_detail(db: Session, settings: Settings, user, competency_id: int,
                      department_id: int | None = None) -> CompetencyDetail:
    cfg = settings.analytics.skills
    k = settings.analytics.min_group_size
    competency = competencies.get(db, competency_id)
    d = _gather(db)
    scope = _scope(db, user, department_id, d)
    assessed = [e for e in sorted(scope.members) if d.levels.get(e)]
    small = len(assessed) < k
    stats = mt.competency_stats((d.pair(e) for e in assessed), cfg.expert_level)
    programs = _programs_for(d).get(competency_id, [])
    targets = [t for t in _targets_in_scope(db, d, scope, user) if t.competency_id == competency_id]
    row = _competency_row(competency_id, stats.get(competency_id, mt.CompetencyStats()), d, assessed, programs,
                          targets[0] if targets else None, cfg, k, small)

    distribution = None
    if not small:
        distribution = [LevelCount(level=lvl, everyone=0, needed=0) for lvl in range(1, 6)]
        for e in assessed:
            held = d.levels[e].get(competency_id)
            if held:
                distribution[held - 1].everyone += 1
                if competency_id in d.pair(e)[0]:
                    distribution[held - 1].needed += 1

    by_department = defaultdict(list)
    for e in assessed:
        by_department[d.record_of[e].department_id].append(e)
    departments = []
    for dep, _depth in _tree_order(d.departments, scope.department_ids):
        s = mt.competency_stats((d.pair(e) for e in by_department.get(dep.id, [])), cfg.expert_level).get(competency_id)
        if s is None or not (s.needed or s.experts):
            continue
        hidden = len(by_department[dep.id]) < k
        departments.append(CompetencyDepartment(
            department_id=dep.id, name=dep.name, needed=s.needed, met=None if hidden or not s.needed else s.met,
            coverage=None if hidden else s.coverage(), experts=None if hidden else s.experts, suppressed=hidden))

    visible = [e for e in assessed if e in scope.visible]
    directory = {}
    experts, below = [], []
    if visible:
        holders = [e for e in visible if d.levels[e].get(competency_id, 0) >= cfg.expert_level]
        gaps = [e for e in visible if d.levels[e].get(competency_id, 0) < d.pair(e)[0].get(competency_id, 0)]
        gaps.sort(key=lambda e: d.levels[e].get(competency_id, 0) - d.pair(e)[0][competency_id])
        gaps = gaps[:10]
        directory = employees.directory(db, [*holders, *gaps])
        experts = sorted((_chip(e, competency_id, d, directory, scope.hr) for e in holders),
                         key=lambda x: (-x.level, x.full_name))
        below = [_chip(e, competency_id, d, directory, scope.hr) for e in gaps]
        audit.record(db, "skills.competency_viewed", user, "competency", competency_id,
                     f"{scope.label}: {len(experts)} experts, {len(below)} below the level")
        db.commit()
    return CompetencyDetail(row=row, description=competency.description, distribution=distribution,
                            departments=departments,
                            trainings=[_training_impact(p, d, assessed, small) for p in programs], targets=targets,
                            experts=experts, furthest_below=below, names_visible=bool(scope.visible))


def _chip(e: int, competency_id: int, d: _Data, directory, hr: bool) -> PersonChip:
    p = directory[e]
    return PersonChip(employee_id=e, full_name=p.full_name, position_title=p.position_title,
                      department_name=p.department_name, level=d.levels[e].get(competency_id, 0),
                      required=d.pair(e)[0].get(competency_id), risk=d.risk.get(e) if hr and d.risk else None)


# ====================================================================================
# Roles and matching (FR-ANL-23)
# ====================================================================================

def _role_facts(db: Session) -> tuple[dict, Counter, dict]:
    positions = {p.id: p for p in organization.list_positions(db)}
    seats = Counter()
    for r in recruitment.requisition_facts(db):
        if r.status == "approved":
            seats[r.position_id] += max(r.seats - r.filled, 0)
    critical = {c.position_id: c for c in career.succession_coverage(db)}
    return positions, seats, critical


def _eligible(d: _Data, people, position, grades: dict[int, str | None]) -> list[int]:
    """People who could move into ``position``: not its holders, and not a step down in grade."""
    return [e for e in people if d.record_of[e].position_id != position.id
            and not mt.step_down(grades.get(d.record_of[e].position_id), position.grade)]


def _bench(position, d: _Data, candidates: list[int], seats: Counter, critical: dict, cfg, posting_id,
           grades: dict[int, str | None]) -> RoleBench:
    required = d.required.get(position.id, {})
    pool = _eligible(d, candidates, position, grades)
    fits = [mt.fit(required, d.levels.get(e, {})).readiness for e in pool]
    c = critical.get(position.id)
    return RoleBench(position_id=position.id, title=position.title, department_id=position.department_id,
                     department_name=position.department_name, grade=position.grade, requirements=len(required),
                     planned=position.planned_headcount, filled=position.actual_headcount, vacant=position.vacant,
                     requisition_seats=seats.get(position.id, 0), critical=c is not None,
                     without_ready_successor=bool(c and c.at_risk), internal_posting_id=posting_id,
                     candidates=len(pool), ready_now=sum(1 for f in fits if f >= cfg.ready_now),
                     ready_soon=sum(1 for f in fits if cfg.ready_soon <= f < cfg.ready_now),
                     best_readiness=max(fits) if fits else None)


def _candidates(d: _Data) -> list[int]:
    """Who could move into a role: assessed people employed today who have not resigned."""
    return [e for e in d.staying(d.record_of) if d.levels.get(e)]


def _benches(db: Session, d: _Data, cfg, only_open: bool, department_ids: set[int] | None) -> list[RoleBench]:
    positions, seats, critical = _role_facts(db)
    grades = {p.id: p.grade for p in positions.values()}
    candidates = _candidates(d)
    out = []
    for p in positions.values():
        if not d.required.get(p.id) or (department_ids is not None and p.department_id not in department_ids):
            continue
        if only_open and not (p.vacant or seats.get(p.id) or p.id in critical):
            continue
        out.append(_bench(p, d, candidates, seats, critical, cfg, recruitment.open_internal_posting_for(db, p.id),
                          grades))
    return sorted(out, key=lambda b: (not b.without_ready_successor, -(max(b.vacant, b.requisition_seats)),
                                      not b.critical, b.title))


def roles(db: Session, settings: Settings, user, department_id: int | None = None, only: str = "open") -> list[RoleBench]:
    if not user.has_any_role(*SEE_ALL):
        raise PermissionDenied("The bench of roles is for HR and executives")
    d = _gather(db)
    ids = kpis.subtree(d.departments, organization.get_department(db, department_id).id) if department_id else None
    return _benches(db, d, settings.analytics.skills, only == "open", ids)


def matches(db: Session, settings: Settings, user, position_id: int) -> RoleMatches:
    cfg = settings.analytics.skills
    position = organization.position_out(db, organization.get_position(db, position_id))
    d = _gather(db)
    required = d.required.get(position.id, {})
    if not required:
        raise ValidationFailed("The position has no required competencies to match people against")
    if user.has_any_role(Role.HR):
        me = employees.viewer_record(db, user)
        pool = [e for e in _candidates(d) if not me or e != me.id]
        label = "Everyone in the company"
    else:
        me = employees.viewer_record(db, user)
        if me is None or not user.has_any_role(Role.MANAGER):
            raise PermissionDenied("Matches are shown to HR and to managers for their direct reports")
        pool = [e for e in _candidates(d) if d.record_of[e].manager_id == me.id]
        label = "Your direct reports"
    positions, seats, critical = _role_facts(db)
    grades = {p.id: p.grade for p in positions.values()}
    pool = _eligible(d, pool, position, grades)
    posting_id = recruitment.open_internal_posting_for(db, position.id)
    bench = _bench(position, d, pool, seats, critical, cfg, posting_id, grades)

    ratings, potentials = performance.latest_ratings(db), career.potential_ratings(db)
    paths = [[s.position_id for s in p.steps] for p in career.list_paths(db)]
    successors = {s.employee_id: s.readiness for s in critical[position.id].successors} if position.id in critical else {}
    suggested = {}
    for s in repo.suggestions(db, pool):
        if s.position_id == position.id:
            suggested.setdefault(s.employee_id, s.created_at.astimezone().date())  # local day, like date.today()
    directory = employees.directory(db, pool)
    names = {c: d.catalog[c].name for c in required}
    ranked = []
    for e in pool:
        f = mt.fit(required, d.levels.get(e, {}))
        on_path = position.id in mt.next_steps(paths, d.record_of[e].position_id)
        ranked.append((mt.match_key(f.readiness, f.gap_levels, ratings.get(e), on_path, directory[e].full_name), e, f,
                       on_path))
    ranked.sort(key=lambda x: x[0])
    items = []
    for _key, e, f, on_path in ranked[:cfg.max_matches]:
        p = directory[e]
        trainings = [x.title for x in d.programs if mt.closes(x.levels, required, d.levels.get(e, {}))]
        items.append(Match(
            employee_id=e, full_name=p.full_name, employee_no=p.employee_no, position_title=p.position_title,
            department_name=p.department_name, readiness=f.readiness, band=mt.band(f.readiness, cfg.ready_now, cfg.ready_soon),
            gap_levels=f.gap_levels, gaps=_gap_items(f, names), rating=ratings.get(e), potential=potentials.get(e),
            on_path=on_path, successor=READINESS.get(successors[e], successors[e]) if e in successors else None,
            risk=d.risk.get(e) if user.has_any_role(Role.HR) and d.risk else None, trainings=trainings,
            suggested_on=suggested.get(e)))
    audit.record(db, "skills.matches_viewed", user, "position", position.id, f"{position.title}: {len(items)} people")
    db.commit()
    return RoleMatches(role=bench, requirements=[Requirement(competency_id=c, name=names[c], level=lvl)
                                                 for c, lvl in sorted(required.items(), key=lambda x: names[x[0]])],
                       items=items, total=len(ranked), scope_label=label)


def _gap_items(f: mt.Fit, names: dict[int, str]) -> list[GapItem]:
    return sorted((GapItem(competency_id=c, name=names[c], required=need, current=held)
                   for c, (need, held) in f.gaps.items()), key=lambda g: (g.current - g.required, g.name))


# ====================================================================================
# A person's opportunities (FR-ANL-24)
# ====================================================================================

def person(db: Session, settings: Settings, user, employee_id: int) -> PersonSkills:
    cfg = settings.analytics.skills
    employee = employees.get(db, employee_id)
    if not _can_see_person(db, user, employee):
        raise PermissionDenied("A person's skills and matches are shown to HR and to their direct manager")
    d = _gather(db)
    if employee_id not in d.record_of:
        raise NotFound("The person is not employed today")
    current_levels = d.levels.get(employee_id, {})
    own_position = d.record_of[employee_id].position_id
    names = {c: x.name for c, x in d.catalog.items()}
    positions, seats, critical = _role_facts(db)
    paths = [[s.position_id for s in p.steps] for p in career.list_paths(db)]
    steps = mt.next_steps(paths, own_position)

    def role_fit(position_id: int) -> RoleFit:
        p = positions[position_id]
        f = mt.fit(d.required.get(position_id, {}), current_levels)
        return RoleFit(position_id=p.id, title=p.title, department_name=p.department_name, readiness=f.readiness,
                       band=mt.band(f.readiness, cfg.ready_now, cfg.ready_soon), gap_levels=f.gap_levels,
                       gaps=_gap_items(f, names), on_path=p.id in steps, vacant=max(p.vacant, seats.get(p.id, 0)),
                       critical=p.id in critical,
                       internal_posting_id=recruitment.open_internal_posting_for(db, p.id) if p.id in steps or p.vacant else None)

    current = role_fit(own_position)
    own_grade = positions[own_position].grade if own_position in positions else None
    others = [role_fit(pid) for pid in d.required if pid != own_position and pid in positions
              and not mt.step_down(own_grade, positions[pid].grade)]
    others.sort(key=lambda r: (-(r.readiness + (10 if r.on_path else 0)), r.gap_levels, r.title))
    top = others[:5]

    # Trainings: for the gaps of the current role, then of the best next step.
    goals = [("Current role", d.required.get(own_position, {}))]
    nxt = next((r for r in top if r.gaps and (r.on_path or not current.gaps)), None)
    if nxt is not None:
        goals.append((nxt.title, d.required.get(nxt.position_id, {})))
    trainings, seen = [], set()
    for label, required in goals:
        for p in d.programs:
            if p.program_id in seen:
                continue
            closed = mt.closes(p.levels, required, current_levels)
            if closed:
                seen.add(p.program_id)
                status = "approved" if employee_id in p.approved else "requested" if employee_id in p.requested else None
                trainings.append(TrainingOption(program_id=p.program_id, title=p.title, start_date=p.start_date,
                                                seats_left=_seats_left(p), for_role=label, status=status,
                                                closes=[f"{names[c]} {a} → {b}" for c, a, b in closed]))

    # Mentoring: competencies short in the company that this person masters.
    company = [e for e in d.record_of if d.levels.get(e)]
    stats = mt.competency_stats((d.pair(e) for e in company), cfg.expert_level)
    mentor = sorted(names[c] for c, lvl in current_levels.items()
                    if lvl >= cfg.expert_level and c in stats and mt.is_short(stats[c], cfg.shortage_coverage))

    ref = employees.directory(db, [employee_id])[employee_id]
    hr = user.has_any_role(Role.HR)
    audit.record(db, "skills.person_viewed", user, "employee", employee_id, f"readiness {current.readiness} %")
    db.commit()
    return PersonSkills(
        employee_id=employee_id, full_name=ref.full_name, employee_no=ref.employee_no, position_id=own_position,
        position_title=ref.position_title, department_name=ref.department_name,
        assessed_on=d.assessed_on.get(employee_id), current=current,
        strengths=[Strength(competency_id=c, name=names[c], level=lvl, required=req)
                   for c, lvl, req in mt.strengths(d.required.get(own_position, {}), current_levels, cfg.expert_level)],
        roles=top, trainings=trainings, mentor_for=mentor,
        rating=performance.latest_ratings(db).get(employee_id), potential=career.potential_ratings(db).get(employee_id),
        risk=d.risk.get(employee_id) if hr and d.risk else None,
        suggestions=[_suggestion_out(s, ref.full_name, positions) for s in repo.suggestions(db, [employee_id])])


# ====================================================================================
# Role suggestions (FR-ANL-26)
# ====================================================================================

def _suggestion_out(s: RoleSuggestion, employee_name: str, positions: dict) -> SuggestionOut:
    p = positions.get(s.position_id)
    return SuggestionOut(id=s.id, employee_id=s.employee_id, employee_name=employee_name, position_id=s.position_id,
                         position_title=p.title if p else "", readiness=s.readiness, note=s.note,
                         created_by_name=s.created_by_name, created_at=s.created_at)


def list_suggestions(db: Session, user) -> list[SuggestionOut]:
    if user.has_any_role(Role.HR):
        items = repo.suggestions(db)
    else:
        me = employees.viewer_record(db, user)
        if me is None or not user.has_any_role(Role.MANAGER):
            raise PermissionDenied("Role suggestions are for HR and managers")
        items = repo.suggestions(db, [e.id for e in employees.direct_reports(db, me)])
    own = employees.viewer_record(db, user)
    items = [s for s in items if not own or s.employee_id != own.id]
    people = employees.directory(db, {s.employee_id for s in items})
    positions = {p.id: p for p in organization.list_positions(db)}
    return [_suggestion_out(s, people[s.employee_id].full_name if s.employee_id in people else "", positions)
            for s in items]


def suggest(db: Session, user, data: SuggestionIn) -> SuggestionOut:
    employee = employees.get(db, data.employee_id)
    if not _can_see_person(db, user, employee):
        raise PermissionDenied("Only HR or the person's direct manager suggests a role")
    if not employee.is_active or employee.termination_date:
        raise Conflict("The person has left or is leaving the company")
    position = organization.get_position(db, data.position_id)
    if position.id == employee.position_id:
        raise Conflict(f"{employee.full_name} already holds this position")
    required = competencies.required_levels(db, position.id)
    if not required:
        raise ValidationFailed("The position has no required competencies to match against")
    previous = repo.latest_suggestion(db, employee.id, position.id)
    if previous and utcnow() - previous.created_at < timedelta(days=SUGGESTION_DAYS):
        raise Conflict(f"{position.title} was already suggested to {employee.full_name} on "
                       f"{previous.created_at:%d %b %Y}")
    f = mt.fit(required, competencies.employee_levels(db, employee.id))
    suggestion = repo.add(db, RoleSuggestion(employee_id=employee.id, position_id=position.id, readiness=f.readiness,
                                             note=data.note, created_by_id=user.id, created_by_name=user.full_name))
    audit.record(db, "role.suggested", user, "employee", employee.id, f"{position.title} ({f.readiness} %)")
    bus.publish("role.suggested", db=db, actor=user, employee_user_id=employee.user_id,
                employee_name=employee.full_name, position_title=position.title, readiness=f.readiness,
                posting_id=recruitment.open_internal_posting_for(db, position.id), suggested_by=user.full_name,
                suggested_by_hr=user.has_any_role(Role.HR), suggester_user_id=user.id,
                manager_user_id=employee.manager.user_id if employee.manager else None)
    db.commit()
    positions = {position.id: organization.position_out(db, position)}
    return _suggestion_out(suggestion, employee.full_name, positions)


# ====================================================================================
# What-if questions of scenario analysis (3.2.5)
# ====================================================================================

@dataclass
class CompetencyChange:
    name: str
    needed_before: int
    needed_after: int
    coverage_before: float | None
    coverage_after: float | None
    gap_people_before: int
    gap_people_after: int
    gap_levels_before: int
    gap_levels_after: int


@dataclass
class WhatIfSkills:
    """Company-wide skill figures today and after trainings and hires (aggregates only, NFR-PRV-10)."""

    assessed: int
    hidden: bool                          # fewer assessed people than the minimum group size
    readiness_before: float | None
    readiness_after: float | None
    gap_people_before: int
    gap_people_after: int
    short_before: list[str]
    short_after: list[str]
    competencies: list[CompetencyChange]
    trained: list[int]                    # participants of each training, in the given order


def what_if(db: Session, settings: Settings, trainings: list[tuple[set[int] | None, int, int, int | None]],
            hires: list[tuple[int, int]]) -> WhatIfSkills:
    """Skill coverage if the trainings were held and the hires were made.

    ``trainings`` are (departments or None for the company, competency, level, most participants or None):
    the people whose role requires the competency above their level take part, the largest gaps first, and
    reach the level, never more than their role requires (the rule of ``matching.closes``). ``hires`` are
    (position, people): new people are assumed to meet the levels the position requires."""
    cfg = settings.analytics.skills
    d = _gather(db)
    people = [e for e in d.staying(d.record_of) if d.levels.get(e)]
    before = {e: d.pair(e) for e in people}
    after = {e: (required, dict(levels)) for e, (required, levels) in before.items()}
    trained, touched = [], set()
    for departments, competency_id, level, most in trainings:
        candidates = [e for e in people if (departments is None or d.record_of[e].department_id in departments)
                      and after[e][1].get(competency_id, 0) < min(level, after[e][0].get(competency_id, 0))]
        candidates.sort(key=lambda e: (after[e][1].get(competency_id, 0) - after[e][0][competency_id], e))
        chosen = candidates[:most] if most else candidates
        for e in chosen:
            after[e][1][competency_id] = min(level, after[e][0][competency_id])
        trained.append(len(chosen))
        touched.add(competency_id)
    extra = []
    for position_id, count in hires:
        required = d.required.get(position_id, {})
        if required:
            extra += [(required, dict(required)) for _ in range(count)]
            touched |= set(required)
    pairs_before, pairs_after = list(before.values()), list(after.values()) + extra
    stats_b = mt.competency_stats(pairs_before, cfg.expert_level)
    stats_a = mt.competency_stats(pairs_after, cfg.expert_level)
    avg_b, _f, gaps_b, _l = mt.readiness_summary([mt.fit(*p) for p in pairs_before])
    avg_a, _f, gaps_a, _l = mt.readiness_summary([mt.fit(*p) for p in pairs_after])

    def short(stats) -> list[str]:
        return sorted(d.catalog[c].name for c, s in stats.items() if mt.is_short(s, cfg.shortage_coverage))

    shown = [c for c in stats_b if c in touched or mt.is_short(stats_b[c], cfg.shortage_coverage)]
    shown += [c for c in touched if c not in stats_b and c in stats_a]
    changes = []
    for c in sorted(set(shown), key=lambda x: d.catalog[x].name):
        b, a = stats_b.get(c, mt.CompetencyStats()), stats_a.get(c, mt.CompetencyStats())
        if not (b.needed or a.needed):
            continue
        changes.append(CompetencyChange(name=d.catalog[c].name, needed_before=b.needed, needed_after=a.needed,
                                        coverage_before=b.coverage(), coverage_after=a.coverage(),
                                        gap_people_before=b.gap_people, gap_people_after=a.gap_people,
                                        gap_levels_before=b.gap_levels, gap_levels_after=a.gap_levels))
    changes.sort(key=lambda x: (-(x.gap_levels_before - x.gap_levels_after), -x.gap_people_before, x.name))
    return WhatIfSkills(assessed=len(people), hidden=len(people) < settings.analytics.min_group_size,
                        readiness_before=avg_b, readiness_after=avg_a, gap_people_before=gaps_b,
                        gap_people_after=gaps_a, short_before=short(stats_b), short_after=short(stats_a),
                        competencies=changes, trained=trained)


def scarce_experts(db: Session, settings: Settings) -> dict[int, list[tuple[str, int, int]]]:
    """{department: [(competency, its experts there, its experts in the company)]} for the needed
    competencies with few experts (thin or scarce bench): a reduction there can take know-how away."""
    cfg = settings.analytics.skills
    d = _gather(db)
    people = [e for e in d.staying(d.record_of) if d.levels.get(e)]
    stats = mt.competency_stats((d.pair(e) for e in people), cfg.expert_level)
    scarce = {c for c, s in stats.items() if mt.scarce(s, cfg.min_experts) and s.experts}
    out: dict[int, Counter] = defaultdict(Counter)
    for e in people:
        for c, level in d.levels[e].items():
            if c in scarce and level >= cfg.expert_level:
                out[d.record_of[e].department_id][c] += 1
    return {dep: sorted(((d.catalog[c].name, n, stats[c].experts) for c, n in counts.items()), key=lambda x: x[0])
            for dep, counts in out.items()}


# ====================================================================================
# Export
# ====================================================================================

def _cell(value) -> str:
    return "" if value is None else str(value)


def overview_csv(db: Session, settings: Settings, user, department_id: int | None = None) -> tuple[str, str]:
    """Indicators, competencies, departments, the heatmap and the targets. No names. Audited."""
    if not user.has_any_role(*SEE_ALL):
        raise PermissionDenied("The export is for HR and executives")
    data = overview(db, settings, user, department_id)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Skills intelligence", data.scope.label, "as of", _today().isoformat()])
    writer.writerow(["assessed people", data.data.assessed, "of", data.data.people])
    writer.writerow([])
    writer.writerow(["indicator", "value", "unit", "note"])
    for k in data.kpis:
        writer.writerow([k.label, "hidden" if k.suppressed else _cell(k.value), k.unit, _cell(k.note)])
    writer.writerow([])
    columns = ["name", "category", "needed", "met", "coverage", "gap_people", "gap_levels", "average", "experts",
               "experts_at_risk", "in_training", "target"]
    writer.writerow(["competency", *columns[1:], "flags"])
    for r in data.competencies:
        writer.writerow([_cell(getattr(r, c)) for c in columns] + [" ".join(r.flags)])
    writer.writerow([])
    writer.writerow(["department", "people", "assessed", "readiness", "fully_ready", "gap_people", "gap_levels", "top_gap"])
    for r in data.departments:
        writer.writerow([r.name, r.people, r.assessed, _cell(r.readiness), _cell(r.fully_ready), _cell(r.gap_people),
                         _cell(r.gap_levels), _cell(r.top_gap)])
    writer.writerow([])
    writer.writerow(["coverage %", *[c.name for c in data.heatmap.columns]])
    for r in data.heatmap.rows:
        writer.writerow([r.name, *["" if c is None else "hidden" if c.suppressed else _cell(c.coverage) for c in r.cells]])
    writer.writerow([])
    writer.writerow(["target", "level", "department", "needed", "have", "in_training", "remaining", "due", "status"])
    for t in data.targets:
        writer.writerow([t.competency_name, t.level, t.department_name, t.people_needed, t.have, t.in_training,
                         t.remaining, t.due_date.isoformat(), t.status])
    audit.record(db, "analytics.skills_exported", user, "department" if department_id else None, department_id,
                 data.scope.label)
    db.commit()
    return f"skills-intelligence-{_today().isoformat()}.csv", out.getvalue()
