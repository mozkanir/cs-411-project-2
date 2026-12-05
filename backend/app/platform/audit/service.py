"""Audit log service (FR-PLT-05, NFR-PRV-02).

Other services call ``record`` inside their own transaction, so an action and its
audit entry are saved together or not at all.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from app.pagination import PageParams
from app.platform.audit import repository
from app.platform.audit.models import AuditLog


def record(
    db: Session,
    action: str,
    actor=None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: str | None = None,
    ip_address: str | None = None,
    actor_email: str | None = None,
) -> None:
    repository.add(
        db,
        AuditLog(
            actor_id=actor.id if actor else None,
            actor_email=actor.email if actor else actor_email,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details,
            ip_address=ip_address,
        ),
    )


def search(
    db: Session,
    params: PageParams,
    action: str | None = None,
    actor: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    return repository.search(db, params, action, actor, date_from, date_to)
