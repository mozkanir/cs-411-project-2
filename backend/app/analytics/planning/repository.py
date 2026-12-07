from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.planning.models import PlanStatus, WorkforcePlan


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def get(db: Session, plan_id: int) -> WorkforcePlan | None:
    return db.get(WorkforcePlan, plan_id)


def find_by_name(db: Session, name: str) -> WorkforcePlan | None:
    return db.scalar(select(WorkforcePlan).where(func.lower(WorkforcePlan.name) == name.lower()))


def list_all(db: Session) -> list[WorkforcePlan]:
    """Approved plan first, then drafts, then archived plans; newest first within each group."""
    order = {PlanStatus.APPROVED: 0, PlanStatus.DRAFT: 1, PlanStatus.ARCHIVED: 2}
    plans = list(db.scalars(select(WorkforcePlan).order_by(WorkforcePlan.updated_at.desc(), WorkforcePlan.id.desc())))
    return sorted(plans, key=lambda p: order.get(p.status, 3))


def approved(db: Session) -> list[WorkforcePlan]:
    return list(db.scalars(select(WorkforcePlan).where(WorkforcePlan.status == PlanStatus.APPROVED)))
