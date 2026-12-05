from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.pagination import PageParams, page_params
from app.platform.auth.dependencies import get_current_user
from app.platform.notifications import service
from app.platform.notifications.schemas import NotificationOut, NotificationPage

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPage)
def list_my_notifications(
    unread_only: bool = Query(False),
    params: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    items, total, unread = service.list_for_user(db, user, params, unread_only)
    return NotificationPage(items=items, total=total, page=params.page, size=params.size, unread=unread)


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return service.mark_read(db, user, notification_id)


@router.post("/read-all", status_code=204)
def mark_all_read(db: Session = Depends(get_db), user=Depends(get_current_user)):
    service.mark_all_read(db, user)
