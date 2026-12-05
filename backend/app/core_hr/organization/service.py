"""Organization & position management (FR-CORE-04, FR-CORE-05, FR-CORE-06).

Business rules:
- department names and codes are unique; position titles are unique within a department;
- a department cannot be moved under itself or one of its sub-departments (no cycles);
- a department with sub-departments or positions cannot be deleted;
- a position's planned headcount cannot drop below the number of people in it;
- positions and departments that appear in employee records cannot be deleted.
Every change is written to the audit log in the same transaction (FR-PLT-05).
"""

from collections import defaultdict

from sqlalchemy.orm import Session

from app.core_hr.employees import repository as employees
from app.core_hr.organization import repository as repo
from app.core_hr.organization.models import Department, Position
from app.core_hr.organization.schemas import (
    DepartmentHeadcount,
    DepartmentNode,
    HeadcountReport,
    PositionOut,
)
from app.errors import Conflict, NotFound, ValidationFailed
from app.platform.audit import service as audit


# ---------- Headcount source ----------

def actual_headcount_by_position(db: Session) -> dict[int, int]:
    """Number of active employees in each position."""
    return employees.count_active_by_position(db)


# ---------- Departments ----------

def get_department(db: Session, department_id: int) -> Department:
    department = repo.get_department(db, department_id)
    if department is None:
        raise NotFound("Department not found")
    return department


def list_departments(db: Session) -> list[Department]:
    return repo.list_departments(db)


def _check_unique_department(db: Session, name: str | None, code: str | None, exclude_id: int | None = None):
    if name is not None:
        existing = repo.find_department_by(db, name=name)
        if existing and existing.id != exclude_id:
            raise Conflict(f"A department named '{name}' already exists")
    if code is not None:
        existing = repo.find_department_by(db, code=code)
        if existing and existing.id != exclude_id:
            raise Conflict(f"The department code '{code}' is already used")


def _check_parent(db: Session, department_id: int | None, parent_id: int | None) -> None:
    if parent_id is None:
        return
    parent = repo.get_department(db, parent_id)
    if parent is None:
        raise ValidationFailed("The parent department does not exist")
    # Walk up from the new parent: reaching the department itself would create a cycle.
    current = parent
    while current is not None:
        if current.id == department_id:
            raise ValidationFailed("A department cannot be placed under itself or one of its sub-departments")
        current = repo.get_department(db, current.parent_id) if current.parent_id else None


def create_department(db: Session, actor, name, code, description=None, parent_id=None) -> Department:
    _check_unique_department(db, name, code)
    _check_parent(db, None, parent_id)
    department = repo.add(db, Department(name=name, code=code, description=description, parent_id=parent_id))
    audit.record(db, "department.created", actor, "department", department.id, f"{code} – {name}")
    db.commit()
    return department


def update_department(db: Session, actor, department_id: int, changes: dict) -> Department:
    department = get_department(db, department_id)
    _check_unique_department(db, changes.get("name"), changes.get("code"), exclude_id=department.id)
    if "parent_id" in changes:
        _check_parent(db, department.id, changes["parent_id"])

    changed = [field for field, value in changes.items() if getattr(department, field) != value]
    for field in changed:
        setattr(department, field, changes[field])
    if changed:
        audit.record(db, "department.updated", actor, "department", department.id, f"changed {', '.join(changed)}")
        db.commit()
    return department


def delete_department(db: Session, actor, department_id: int) -> None:
    department = get_department(db, department_id)
    if repo.count_children(db, department.id):
        raise Conflict("Move or delete the sub-departments first")
    if repo.count_positions(db, department.id):
        raise Conflict("Move or delete the positions of this department first")
    if employees.department_in_use(db, department.id):
        raise Conflict("This department appears in employee records and cannot be deleted")
    audit.record(db, "department.deleted", actor, "department", department.id, f"{department.code} – {department.name}")
    repo.delete(db, department)
    db.commit()


def organization_tree(db: Session) -> list[DepartmentNode]:
    """The department hierarchy as a tree, with headcount per department (FR-CORE-05)."""
    departments = repo.list_departments(db)
    positions = repo.list_positions(db)
    actual = actual_headcount_by_position(db)

    stats = defaultdict(lambda: {"position_count": 0, "planned_headcount": 0, "actual_headcount": 0})
    for p in positions:
        s = stats[p.department_id]
        s["position_count"] += 1
        s["planned_headcount"] += p.planned_headcount
        s["actual_headcount"] += actual.get(p.id, 0)

    nodes = {
        d.id: DepartmentNode(
            id=d.id, name=d.name, code=d.code, description=d.description, parent_id=d.parent_id,
            children=[], **stats[d.id],
        )
        for d in departments
    }
    roots = []
    for node in nodes.values():
        parent = nodes.get(node.parent_id)
        (parent.children if parent else roots).append(node)
    return roots


# ---------- Positions ----------

def _to_out(position: Position, department_name: str, actual: int) -> PositionOut:
    return PositionOut(
        id=position.id, title=position.title, department_id=position.department_id,
        department_name=department_name, grade=position.grade, description=position.description,
        planned_headcount=position.planned_headcount, actual_headcount=actual,
        vacant=max(position.planned_headcount - actual, 0),
    )


def list_positions(db: Session, department_id: int | None = None) -> list[PositionOut]:
    names = {d.id: d.name for d in repo.list_departments(db)}
    actual = actual_headcount_by_position(db)
    return [_to_out(p, names.get(p.department_id, ""), actual.get(p.id, 0))
            for p in repo.list_positions(db, department_id)]


def get_position(db: Session, position_id: int) -> Position:
    position = repo.get_position(db, position_id)
    if position is None:
        raise NotFound("Position not found")
    return position


def position_out(db: Session, position: Position) -> PositionOut:
    department = get_department(db, position.department_id)
    return _to_out(position, department.name, actual_headcount_by_position(db).get(position.id, 0))


def _check_unique_position(db: Session, department_id: int, title: str, exclude_id: int | None = None):
    existing = repo.find_position(db, department_id, title)
    if existing and existing.id != exclude_id:
        raise Conflict(f"The department already has a position called '{title}'")


def create_position(db: Session, actor, title, department_id, grade=None, planned_headcount=1, description=None):
    get_department(db, department_id)
    _check_unique_position(db, department_id, title)
    position = repo.add(db, Position(title=title, department_id=department_id, grade=grade,
                                     planned_headcount=planned_headcount, description=description))
    audit.record(db, "position.created", actor, "position", position.id,
                 f"{title} ({planned_headcount}) in department #{department_id}")
    db.commit()
    return position_out(db, position)


def update_position(db: Session, actor, position_id: int, changes: dict) -> PositionOut:
    position = get_position(db, position_id)
    department_id = changes.get("department_id", position.department_id)
    if "department_id" in changes:
        get_department(db, department_id)
    if "title" in changes or "department_id" in changes:
        _check_unique_position(db, department_id, changes.get("title", position.title), exclude_id=position.id)
    if "planned_headcount" in changes:
        filled = actual_headcount_by_position(db).get(position.id, 0)
        if changes["planned_headcount"] < filled:
            raise ValidationFailed(f"This position already has {filled} people; the planned headcount cannot be lower")

    changed = [field for field, value in changes.items() if getattr(position, field) != value]
    for field in changed:
        setattr(position, field, changes[field])
    if changed:
        audit.record(db, "position.updated", actor, "position", position.id, f"changed {', '.join(changed)}")
        db.commit()
    return position_out(db, position)


def delete_position(db: Session, actor, position_id: int) -> None:
    position = get_position(db, position_id)
    if actual_headcount_by_position(db).get(position.id, 0):
        raise Conflict("People are assigned to this position; move them first")
    if employees.position_in_use(db, position.id):
        raise Conflict("This position appears in employee records and cannot be deleted")
    audit.record(db, "position.deleted", actor, "position", position.id, position.title)
    repo.delete(db, position)
    db.commit()


# ---------- Headcount ----------

def headcount_report(db: Session) -> HeadcountReport:
    """Planned vs. actual headcount per department and the list of vacant positions (FR-CORE-06)."""
    positions = list_positions(db)
    per_department = defaultdict(lambda: [0, 0])
    for p in positions:
        per_department[p.department_id][0] += p.planned_headcount
        per_department[p.department_id][1] += p.actual_headcount

    departments = []
    for d in repo.list_departments(db):
        planned, actual = per_department[d.id]
        departments.append(DepartmentHeadcount(
            department_id=d.id, name=d.name, code=d.code,
            planned=planned, actual=actual, vacant=max(planned - actual, 0),
        ))

    planned = sum(d.planned for d in departments)
    actual = sum(d.actual for d in departments)
    vacancies = sorted((p for p in positions if p.vacant > 0), key=lambda p: (-p.vacant, p.title))
    return HeadcountReport(planned=planned, actual=actual, vacant=sum(d.vacant for d in departments),
                           departments=departments, vacancies=vacancies)
