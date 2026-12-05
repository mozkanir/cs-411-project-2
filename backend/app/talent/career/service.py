"""Career & succession planning (FR-TAL-16, FR-TAL-17, FR-TAL-18).

- Career paths are ordered positions defined by HR. An employee sees the next steps from
  their position, how ready they are (share of the required competency levels they have),
  their skill gaps and any open internal job for that position (AD-11, AD-12).
- Talent review: managers rate the potential of their direct reports (low / medium /
  high). The 9-box grid combines it with the latest final performance rating:
  ratings 1–2 are low, 3 medium, 4–5 high. An employee is a high potential with high
  potential and a rating of at least ``high_potential_min_rating``.
- Succession: HR marks critical positions and nominates successors with a readiness;
  a critical position without a successor who is ready now is at risk.

Access: 9-box – HR and executives see everyone, managers their direct reports;
succession – HR (changes) and executives (read).
"""

from datetime import date

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.roles import Role
from app.talent.career import repository as repo
from app.talent.career.models import (
    CareerPath,
    CareerPathStep,
    CriticalPosition,
    Potential,
    PotentialRating,
    Readiness,
    Successor,
)
from app.talent.career.schemas import (
    CareerView,
    CriticalOut,
    NextStep,
    NineBoxEntry,
    PathIn,
    PathOut,
    PathStepOut,
    PotentialIn,
    SuccessorIn,
    SuccessorOut,
)
from app.talent.competencies import service as competencies
from app.talent.performance import service as performance
from app.talent.recruitment import service as recruitment

LEVEL = {Potential.LOW: 0, Potential.MEDIUM: 1, Potential.HIGH: 2}
BOX_LABELS = {
    (2, 2): "Star", (2, 1): "High potential", (2, 0): "Rough diamond",
    (1, 2): "High performer", (1, 1): "Core player", (1, 0): "Inconsistent",
    (0, 2): "Trusted professional", (0, 1): "Effective", (0, 0): "Underperformer",
}
ALL_ACCESS = (Role.HR, Role.EXECUTIVE)


# ---------- Career paths (FR-TAL-16) ----------

def _path_out(db: Session, path: CareerPath) -> PathOut:
    steps = []
    for step in path.steps:
        position = organization.position_out(db, organization.get_position(db, step.position_id))
        steps.append(PathStepOut(step_no=step.step_no, position_id=position.id, position_title=position.title,
                                 department_name=position.department_name))
    return PathOut(id=path.id, name=path.name, description=path.description, steps=steps)


def list_paths(db: Session) -> list[PathOut]:
    return [_path_out(db, p) for p in repo.paths(db)]


def _save_path(db: Session, actor, path: CareerPath, data: PathIn) -> PathOut:
    existing = repo.find_path(db, data.name)
    if existing and existing.id != path.id:
        raise Conflict(f'A career path named "{data.name}" already exists')
    for position_id in data.position_ids:
        organization.get_position(db, position_id)
    path.name, path.description = data.name, data.description
    path.steps = [CareerPathStep(position_id=pid, step_no=i + 1) for i, pid in enumerate(data.position_ids)]
    if path.id is None:
        repo.add(db, path)
    audit.record(db, "career_path.saved", actor, "career_path", path.id, path.name)
    db.commit()
    db.refresh(path)
    return _path_out(db, path)


def create_path(db: Session, actor, data: PathIn) -> PathOut:
    return _save_path(db, actor, CareerPath(), data)


def replace_path(db: Session, actor, path_id: int, data: PathIn) -> PathOut:
    path = repo.get_path(db, path_id)
    if path is None:
        raise NotFound("Career path not found")
    return _save_path(db, actor, path, data)


def delete_path(db: Session, actor, path_id: int) -> None:
    path = repo.get_path(db, path_id)
    if path is None:
        raise NotFound("Career path not found")
    audit.record(db, "career_path.deleted", actor, "career_path", path.id, path.name)
    repo.delete(db, path)
    db.commit()


def career_view(db: Session, user, employee_id: int | None = None) -> CareerView:
    employee = employees.get_for(db, user, employee_id) if employee_id else employees.get_own(db, user)
    current = competencies.employee_levels(db, employee.id)
    catalog = competencies.names(db)
    paths = repo.paths_with_position(db, employee.position_id)
    next_steps, seen = [], set()
    for path in paths:
        order = [s.position_id for s in path.steps]
        for position_id in order[order.index(employee.position_id) + 1:][:2]:  # the next two steps
            if position_id in seen:
                continue
            seen.add(position_id)
            position = organization.position_out(db, organization.get_position(db, position_id))
            required = competencies.required_levels(db, position_id)
            next_steps.append(NextStep(
                path_name=path.name, position_id=position_id, position_title=position.title,
                department_name=position.department_name, readiness=competencies.readiness(required, current),
                gaps=[g for g in competencies.gaps(required, current, catalog) if g.gap > 0],
                open_posting_id=recruitment.open_internal_posting_for(db, position_id)))
    return CareerView(employee_id=employee.id, employee_name=employee.full_name, position_id=employee.position_id,
                      position_title=employee.position.title, paths=[_path_out(db, p) for p in paths],
                      next_steps=next_steps)


# ---------- Talent review (FR-TAL-17) ----------

def _can_rate(db: Session, user, employee) -> bool:
    if employee.user_id == user.id:
        return False
    if user.has_any_role(Role.HR):
        return True
    me = employees.viewer_record(db, user)
    return me is not None and employee.manager_id == me.id


def _perf_level(rating: int | None) -> int | None:
    if rating is None:
        return None
    return 0 if rating <= 2 else 1 if rating == 3 else 2


def _box(rating: int | None, potential: str | None) -> tuple[int | None, str | None]:
    perf = _perf_level(rating)
    if perf is None or potential is None:
        return None, None
    pot = LEVEL[potential]
    return pot * 3 + perf + 1, BOX_LABELS[(pot, perf)]


def rate_potential(db: Session, settings: Settings, user, employee_id: int, data: PotentialIn) -> NineBoxEntry:
    employee = employees.get(db, employee_id)
    if not _can_rate(db, user, employee):
        raise PermissionDenied("Only HR or the employee's manager can rate potential")
    if not employee.is_active:
        raise Conflict("A former employee cannot be rated")
    repo.add(db, PotentialRating(employee_id=employee.id, potential=data.potential, note=data.note,
                                 rated_by_id=user.id, rated_by_name=user.full_name))
    audit.record(db, "talent.potential_rated", user, "employee", employee.id, data.potential)
    db.commit()
    return _entries(db, user, [employee], settings.talent.high_potential_min_rating)[0]


def _entries(db: Session, user, people, threshold: int) -> list[NineBoxEntry]:
    ratings = performance.latest_ratings(db)
    potentials = repo.latest_potentials(db)
    result = []
    for e in people:
        rating, pot = ratings.get(e.id), potentials.get(e.id)
        box, label = _box(rating, pot.potential if pot else None)
        result.append(NineBoxEntry(
            employee_id=e.id, full_name=e.full_name, position_title=e.position.title,
            department_name=e.department.name, performance=rating, potential=pot.potential if pot else None,
            potential_rated_by=pot.rated_by_name if pot else None, box=box, box_label=label,
            high_potential=bool(pot and pot.potential == Potential.HIGH and rating and rating >= threshold),
            can_rate=_can_rate(db, user, e)))
    return result


def nine_box(db: Session, settings: Settings, user, department_id: int | None = None) -> list[NineBoxEntry]:
    if user.has_any_role(*ALL_ACCESS):
        today = date.today()
        people = [e for e in employees.employed_in(db, today, today) if e.is_active]
    else:
        me = employees.viewer_record(db, user)
        people = employees.direct_reports(db, me) if me else []
        if not people and not user.has_any_role(Role.MANAGER):
            raise PermissionDenied("The talent review is for managers, HR and executives")
    if department_id:
        people = [e for e in people if e.department_id == department_id]
    people = sorted(people, key=lambda e: e.full_name)
    return _entries(db, user, people, settings.talent.high_potential_min_rating)


def potential_ratings(db: Session) -> dict[int, str]:
    """``{employee_id: potential}`` (Module 3)."""
    return {eid: r.potential for eid, r in repo.latest_potentials(db).items()}


# ---------- Succession (FR-TAL-18) ----------

def _successor_out(db: Session, s: Successor, ratings, potentials) -> SuccessorOut:
    employee = employees.get(db, s.employee_id)
    pot = potentials.get(employee.id)
    return SuccessorOut(id=s.id, employee_id=employee.id, full_name=employee.full_name,
                        position_title=employee.position.title, readiness=s.readiness,
                        performance=ratings.get(employee.id), potential=pot.potential if pot else None,
                        note=s.note, nominated_by_name=s.nominated_by_name, created_at=s.created_at)


ORDER = {Readiness.NOW: 0, Readiness.ONE_TWO_YEARS: 1, Readiness.THREE_PLUS_YEARS: 2}


def _critical_out(db: Session, cp: CriticalPosition, ratings=None, potentials=None) -> CriticalOut:
    ratings = ratings if ratings is not None else performance.latest_ratings(db)
    potentials = potentials if potentials is not None else repo.latest_potentials(db)
    position = organization.position_out(db, organization.get_position(db, cp.position_id))
    successors = sorted((_successor_out(db, s, ratings, potentials) for s in cp.successors),
                        key=lambda s: (ORDER[s.readiness], s.full_name))
    ready = sum(1 for s in successors if s.readiness == Readiness.NOW)
    return CriticalOut(id=cp.id, position_id=position.id, position_title=position.title,
                       department_name=position.department_name, reason=cp.reason,
                       incumbents=position.actual_headcount, successors=successors, ready_now=ready,
                       at_risk=ready == 0)


def succession_plan(db: Session) -> list[CriticalOut]:
    ratings, potentials = performance.latest_ratings(db), repo.latest_potentials(db)
    plan = [_critical_out(db, cp, ratings, potentials) for cp in repo.critical_positions(db)]
    return sorted(plan, key=lambda c: (not c.at_risk, c.position_title))


def mark_critical(db: Session, actor, position_id: int, reason: str | None) -> CriticalOut:
    position = organization.get_position(db, position_id)
    if repo.critical_for(db, position.id):
        raise Conflict(f"{position.title} is already a critical position")
    cp = repo.add(db, CriticalPosition(position_id=position.id, reason=reason))
    audit.record(db, "succession.critical_marked", actor, "position", position.id, position.title)
    db.commit()
    return _critical_out(db, cp)


def unmark_critical(db: Session, actor, critical_id: int) -> None:
    cp = _get_critical(db, critical_id)
    audit.record(db, "succession.critical_removed", actor, "position", cp.position_id)
    repo.delete(db, cp)
    db.commit()


def _get_critical(db: Session, critical_id: int) -> CriticalPosition:
    cp = repo.get_critical(db, critical_id)
    if cp is None:
        raise NotFound("Critical position not found")
    return cp


def nominate(db: Session, actor, critical_id: int, data: SuccessorIn) -> CriticalOut:
    cp = _get_critical(db, critical_id)
    employee = employees.get(db, data.employee_id)
    if not employee.is_active:
        raise ValidationFailed("A former employee cannot be a successor")
    if employee.position_id == cp.position_id:
        raise Conflict(f"{employee.full_name} already holds this position")
    existing = next((s for s in cp.successors if s.employee_id == employee.id), None)
    if existing:  # nominating again updates the readiness
        existing.readiness, existing.note = data.readiness, data.note
    else:
        cp.successors.append(Successor(employee_id=employee.id, readiness=data.readiness, note=data.note,
                                       nominated_by_name=actor.full_name))
    audit.record(db, "succession.nominated", actor, "employee", employee.id, data.readiness)
    db.commit()
    db.refresh(cp)
    return _critical_out(db, cp)


def remove_successor(db: Session, actor, successor_id: int) -> CriticalOut:
    successor = repo.get_successor(db, successor_id)
    if successor is None:
        raise NotFound("Successor not found")
    cp = successor.critical_position
    audit.record(db, "succession.removed", actor, "employee", successor.employee_id)
    repo.delete(db, successor)
    db.commit()
    db.refresh(cp)
    return _critical_out(db, cp)


def succession_coverage(db: Session) -> list[CriticalOut]:
    """Per critical position: successors and whether one is ready now (Module 3)."""
    return succession_plan(db)
