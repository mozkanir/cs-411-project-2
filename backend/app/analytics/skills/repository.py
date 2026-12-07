from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.skills.models import RoleSuggestion, SkillTarget


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def targets(db: Session) -> list[SkillTarget]:
    return list(db.scalars(select(SkillTarget).order_by(SkillTarget.due_date, SkillTarget.id)))


def get_target(db: Session, target_id: int) -> SkillTarget | None:
    return db.get(SkillTarget, target_id)


def find_target(db: Session, competency_id: int, level: int, department_id: int | None) -> SkillTarget | None:
    stmt = select(SkillTarget).where(SkillTarget.competency_id == competency_id, SkillTarget.level == level)
    stmt = stmt.where(SkillTarget.department_id.is_(None) if department_id is None
                      else SkillTarget.department_id == department_id)
    return db.scalar(stmt)


def suggestions(db: Session, employee_ids=None) -> list[RoleSuggestion]:
    stmt = select(RoleSuggestion)
    if employee_ids is not None:
        stmt = stmt.where(RoleSuggestion.employee_id.in_(list(employee_ids)))
    return list(db.scalars(stmt.order_by(RoleSuggestion.created_at.desc(), RoleSuggestion.id.desc())))


def latest_suggestion(db: Session, employee_id: int, position_id: int) -> RoleSuggestion | None:
    return db.scalar(select(RoleSuggestion).where(RoleSuggestion.employee_id == employee_id,
                                                  RoleSuggestion.position_id == position_id)
                     .order_by(RoleSuggestion.created_at.desc()))
