from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core_hr.requests.models import OPEN_STATUSES, HRRequest
from app.pagination import PageParams


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def get(db: Session, request_id: int) -> HRRequest | None:
    return db.get(HRRequest, request_id)


def search(db: Session, params: PageParams, status: str | None = None,
           employee_id: int | None = None) -> tuple[list[HRRequest], int]:
    """``status`` may be ``active`` for open and in-progress requests."""
    stmt = select(HRRequest)
    if status == "active":
        stmt = stmt.where(HRRequest.status.in_(OPEN_STATUSES))
    elif status:
        stmt = stmt.where(HRRequest.status == status)
    if employee_id:
        stmt = stmt.where(HRRequest.employee_id == employee_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(HRRequest.created_at.desc(), HRRequest.id.desc())
                       .offset(params.offset).limit(params.size)).all()
    return list(items), total
