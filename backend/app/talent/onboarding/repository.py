from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.pagination import PageParams
from app.talent.onboarding.models import Checklist, ChecklistTask, ChecklistTemplate


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def templates(db: Session) -> list[ChecklistTemplate]:
    return list(db.scalars(select(ChecklistTemplate).order_by(ChecklistTemplate.kind, ChecklistTemplate.name)))


def get_template(db: Session, template_id: int) -> ChecklistTemplate | None:
    return db.get(ChecklistTemplate, template_id)


def template_for(db: Session, kind: str, department_id: int | None) -> ChecklistTemplate | None:
    """The department's own active template, otherwise the default one."""
    found = db.scalar(select(ChecklistTemplate).where(
        ChecklistTemplate.kind == kind, ChecklistTemplate.is_active, ChecklistTemplate.department_id == department_id))
    return found or db.scalar(select(ChecklistTemplate).where(
        ChecklistTemplate.kind == kind, ChecklistTemplate.is_active, ChecklistTemplate.department_id.is_(None)))


def count_templates(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ChecklistTemplate))


def get_checklist(db: Session, checklist_id: int) -> Checklist | None:
    return db.get(Checklist, checklist_id)


def open_checklist(db: Session, employee_id: int, kind: str) -> Checklist | None:
    return db.scalar(select(Checklist).where(Checklist.employee_id == employee_id, Checklist.kind == kind,
                                             Checklist.completed_at.is_(None)))


def search_checklists(db: Session, params: PageParams, kind: str | None = None, status: str | None = None,
                      employee_ids: list[int] | None = None):
    stmt = select(Checklist)
    if kind:
        stmt = stmt.where(Checklist.kind == kind)
    if status == "open":
        stmt = stmt.where(Checklist.completed_at.is_(None))
    elif status == "completed":
        stmt = stmt.where(Checklist.completed_at.is_not(None))
    if employee_ids is not None:
        stmt = stmt.where(Checklist.employee_id.in_(employee_ids))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(Checklist.start_date.desc(), Checklist.id.desc())
                       .offset(params.offset).limit(params.size)).all()
    return list(items), total


def get_task(db: Session, task_id: int) -> ChecklistTask | None:
    return db.get(ChecklistTask, task_id)


def tasks_for(db: Session, user_id: int, pools: list[str], include_done: bool) -> list[ChecklistTask]:
    """Tasks assigned to the user, plus the unassigned tasks of the pools they belong to (HR, IT)."""
    condition = ChecklistTask.assignee_user_id == user_id
    if pools:
        condition = or_(condition, (ChecklistTask.assignee_user_id.is_(None)) & ChecklistTask.responsible.in_(pools))
    stmt = select(ChecklistTask).where(condition)
    if not include_done:
        stmt = stmt.where(ChecklistTask.completed_at.is_(None))
    return list(db.scalars(stmt.order_by(ChecklistTask.due_date, ChecklistTask.id).limit(200)))


def overdue_count(db: Session, today: date) -> int:
    return db.scalar(select(func.count()).select_from(ChecklistTask)
                     .where(ChecklistTask.completed_at.is_(None), ChecklistTask.due_date < today))
