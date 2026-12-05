from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.pagination import PageParams
from app.platform.notifications.models import Notification


def add(db: Session, notification: Notification) -> Notification:
    db.add(notification)
    return notification


def get_for_user(db: Session, notification_id: int, user_id: int) -> Notification | None:
    return db.scalar(
        select(Notification).where(Notification.id == notification_id, Notification.user_id == user_id)
    )


def list_for_user(
    db: Session, user_id: int, params: PageParams, unread_only: bool = False
) -> tuple[list[Notification], int]:
    stmt = select(Notification).where(Notification.user_id == user_id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(
        stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset(params.offset)
        .limit(params.size)
    ).all()
    return list(items), total


def count_unread(db: Session, user_id: int) -> int:
    return db.scalar(
        select(func.count()).where(Notification.user_id == user_id, Notification.is_read.is_(False))
    )


def mark_all_read(db: Session, user_id: int, when: datetime) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
        .values(is_read=True, read_at=when)
    )
