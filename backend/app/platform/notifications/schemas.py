from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.pagination import Page


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    title: str
    body: str | None
    link: str | None
    is_read: bool


class NotificationPage(Page[NotificationOut]):
    unread: int
