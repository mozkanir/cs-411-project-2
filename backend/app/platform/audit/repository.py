from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.pagination import PageParams
from app.platform.audit.models import AuditLog


def add(db: Session, entry: AuditLog) -> AuditLog:
    db.add(entry)
    return entry


def search(
    db: Session,
    params: PageParams,
    action: str | None = None,
    actor: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if actor:
        stmt = stmt.where(func.lower(AuditLog.actor_email).contains(actor.lower()))
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at <= date_to)

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(
        stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset(params.offset).limit(params.size)
    ).all()
    return list(items), total
