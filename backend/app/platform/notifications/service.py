"""Notification service (FR-PLT-06).

Other modules do not call this service directly for business events: they publish
an event, and the handlers in ``handlers.py`` turn it into notifications (AD-4).
"""

from sqlalchemy.orm import Session

from app.database import utcnow
from app.errors import NotFound
from app.pagination import PageParams
from app.platform.notifications import repository
from app.platform.notifications.models import Notification


def notify(db: Session, user_id: int, title: str, body: str | None = None, link: str | None = None) -> None:
    """Add a notification inside the caller's transaction."""
    repository.add(db, Notification(user_id=user_id, title=title, body=body, link=link))


def list_for_user(db: Session, user, params: PageParams, unread_only: bool = False):
    items, total = repository.list_for_user(db, user.id, params, unread_only)
    return items, total, repository.count_unread(db, user.id)


def mark_read(db: Session, user, notification_id: int) -> Notification:
    notification = repository.get_for_user(db, notification_id, user.id)
    if notification is None:
        # Another user's notification is reported as "not found" so its existence is not revealed.
        raise NotFound("Notification not found")
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = utcnow()
        db.commit()
    return notification


def mark_all_read(db: Session, user) -> None:
    repository.mark_all_read(db, user.id, utcnow())
    db.commit()
