"""Competency catalog (FR-TAL-13, AD-12).

One definition of each skill and its levels (1–5) is shared by recruitment (match
score), learning (skill gaps), career paths and Module 3 (skills intelligence).

Access:
- every internal user can read the catalog and the requirements of positions;
- only HR changes the catalog and the requirements;
- an employee's levels are visible to HR, the employee and their manager, and are
  assessed by HR or the employee's direct manager (not by the employee).
"""

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied
from app.platform.audit import service as audit
from app.platform.roles import Role
from app.talent.competencies import repository as repo
from app.talent.competencies.models import LEVEL_NAMES, Competency, EmployeeCompetency, PositionCompetency
from app.talent.competencies.schemas import CompetencyCreate, LevelItem, LevelOut, SkillGap


# ---------- Catalog ----------

def list_competencies(db: Session) -> list[Competency]:
    return repo.list_all(db)


def get(db: Session, competency_id: int) -> Competency:
    competency = repo.get(db, competency_id)
    if competency is None:
        raise NotFound("Competency not found")
    return competency


def names(db: Session) -> dict[int, Competency]:
    return {c.id: c for c in repo.list_all(db)}


def _check_unique(db: Session, name: str, exclude_id: int | None = None) -> None:
    existing = repo.find_by_name(db, name)
    if existing and existing.id != exclude_id:
        raise Conflict(f'A competency named "{name}" already exists')


def create(db: Session, actor, data: CompetencyCreate) -> Competency:
    _check_unique(db, data.name)
    competency = repo.add(db, Competency(**data.model_dump()))
    audit.record(db, "competency.created", actor, "competency", competency.id, competency.name)
    db.commit()
    return competency


def update(db: Session, actor, competency_id: int, changes: dict) -> Competency:
    competency = get(db, competency_id)
    changes = {k: v for k, v in changes.items() if v is not None or k == "description"}
    if changes.get("name"):
        _check_unique(db, changes["name"], competency.id)
    for field, value in changes.items():
        setattr(competency, field, value)
    audit.record(db, "competency.updated", actor, "competency", competency.id, competency.name)
    db.commit()
    return competency


def delete(db: Session, actor, competency_id: int) -> None:
    competency = get(db, competency_id)
    if repo.in_use(db, competency.id):
        raise Conflict("This competency is used by positions or employees and cannot be deleted")
    audit.record(db, "competency.deleted", actor, "competency", competency.id, competency.name)
    repo.delete_entity(db, competency)
    db.commit()


def _check_competencies(db: Session, items: list[LevelItem]) -> dict[int, Competency]:
    catalog = names(db)
    unknown = [i.competency_id for i in items if i.competency_id not in catalog]
    if unknown:
        raise NotFound(f"Unknown competency id(s): {', '.join(map(str, unknown))}")
    return catalog


# ---------- Requirements of positions ----------

def required_levels(db: Session, position_id: int) -> dict[int, int]:
    """``{competency_id: required_level}`` of a position (also used by other modules)."""
    return {r.competency_id: r.required_level for r in repo.position_requirements(db, position_id)}


def position_requirements(db: Session, position_id: int) -> list[LevelOut]:
    organization.get_position(db, position_id)  # 404 for unknown positions
    catalog = names(db)
    rows = sorted(repo.position_requirements(db, position_id), key=lambda r: catalog[r.competency_id].name)
    return [_level_out(catalog[r.competency_id], r.required_level) for r in rows]


def set_position_requirements(db: Session, actor, position_id: int, items: list[LevelItem]) -> list[LevelOut]:
    position = organization.get_position(db, position_id)
    _check_competencies(db, items)
    repo.replace_position_requirements(db, position.id, [
        PositionCompetency(position_id=position.id, competency_id=i.competency_id, required_level=i.level)
        for i in items])
    audit.record(db, "position.competencies_set", actor, "position", position.id,
                 f"{position.title}: {len(items)} competencies")
    db.commit()
    return position_requirements(db, position.id)


# ---------- Levels of employees ----------

def _can_assess(db: Session, user, employee) -> bool:
    if employee.user_id == user.id:
        return False
    if user.has_any_role(Role.HR):
        return True
    me = employees.viewer_record(db, user)
    return me is not None and employee.manager_id == me.id


def employee_levels(db: Session, employee_id: int) -> dict[int, int]:
    """``{competency_id: level}`` of an employee (also used by other modules)."""
    return {r.competency_id: r.level for r in repo.employee_levels(db, employee_id)}


def all_employee_levels(db: Session) -> dict[int, dict[int, int]]:
    """``{employee_id: {competency_id: level}}`` for analytics (Module 3)."""
    result: dict[int, dict[int, int]] = {}
    for r in repo.all_employee_levels(db):
        result.setdefault(r.employee_id, {})[r.competency_id] = r.level
    return result


def all_required_levels(db: Session) -> dict[int, dict[int, int]]:
    """``{position_id: {competency_id: required_level}}`` of every position, in one query (Module 3)."""
    result: dict[int, dict[int, int]] = {}
    for r in repo.all_position_requirements(db):
        result.setdefault(r.position_id, {})[r.competency_id] = r.required_level
    return result


def assessed_on(db: Session) -> dict[int, date]:
    """``{employee_id: day of the latest assessment}``, in one query (Module 3: how current the levels are)."""
    return {employee_id: (at.date() if isinstance(at, datetime) else at)
            for employee_id, at in repo.latest_assessments(db) if at is not None}


def employee_profile(db: Session, user, employee_id: int) -> list[LevelOut]:
    employee = employees.get_for(db, user, employee_id)  # HR, payroll, self or the manager
    catalog = names(db)
    rows = sorted(repo.employee_levels(db, employee.id), key=lambda r: catalog[r.competency_id].name)
    return [_level_out(catalog[r.competency_id], r.level, r.assessed_by_name, r.updated_at) for r in rows]


def assess(db: Session, user, employee_id: int, items: list[LevelItem]) -> list[LevelOut]:
    """Record the levels given; competencies not in the list keep their current level."""
    employee = employees.get(db, employee_id)
    if not _can_assess(db, user, employee):
        raise PermissionDenied("Only HR or the employee's manager can assess competencies")
    if not employee.is_active:
        raise Conflict("A former employee cannot be assessed")
    _check_competencies(db, items)
    for item in items:
        row = repo.employee_level(db, employee.id, item.competency_id)
        if row is None:
            row = repo.add(db, EmployeeCompetency(employee_id=employee.id, competency_id=item.competency_id,
                                                  level=item.level))
        row.level = item.level
        row.assessed_by_id, row.assessed_by_name = user.id, user.full_name
        row.updated_at = utcnow()
    audit.record(db, "employee.competencies_assessed", user, "employee", employee.id,
                 f"{len(items)} competencies")
    db.commit()
    return employee_profile(db, user, employee.id)


def raise_level(db: Session, employee_id: int, competency_id: int, level: int, actor) -> None:
    """Raise a level after a completed training, inside the caller's transaction (FR-TAL-14)."""
    row = repo.employee_level(db, employee_id, competency_id)
    if row is None:
        repo.add(db, EmployeeCompetency(employee_id=employee_id, competency_id=competency_id, level=level,
                                        assessed_by_id=actor.id, assessed_by_name="Training completed"))
    elif row.level < level:
        row.level = level
        row.assessed_by_id, row.assessed_by_name = actor.id, "Training completed"


# ---------- Skill gaps ----------

def gaps(required: dict[int, int], current: dict[int, int], catalog: dict[int, Competency]) -> list[SkillGap]:
    """Compare levels; the largest gaps come first."""
    rows = [SkillGap(competency_id=cid, competency_name=catalog[cid].name, category=catalog[cid].category,
                     required=level, current=current.get(cid, 0), gap=max(0, level - current.get(cid, 0)))
            for cid, level in required.items()]
    return sorted(rows, key=lambda g: (-g.gap, g.competency_name))


def readiness(required: dict[int, int], current: dict[int, int]) -> int:
    """Percent of the required levels an employee already has (100 when nothing is required)."""
    if not required:
        return 100
    return round(100 * sum(min(current.get(c, 0), lvl) / lvl for c, lvl in required.items()) / len(required))


def skill_gaps(db: Session, employee_id: int, position_id: int) -> list[SkillGap]:
    """Gaps between an employee's levels and a position's requirements (FR-TAL-15, FR-TAL-16)."""
    return gaps(required_levels(db, position_id), employee_levels(db, employee_id), names(db))


def _level_out(competency: Competency, level: int, by=None, at=None) -> LevelOut:
    return LevelOut(competency_id=competency.id, competency_name=competency.name, category=competency.category,
                    level=level, level_name=LEVEL_NAMES[level], assessed_by_name=by, assessed_at=at)
