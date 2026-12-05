"""Audit log API (FR-PLT-05). Administrators only."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.audit import service
from app.platform.audit.schemas import AuditLogOut
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("", response_model=Page[AuditLogOut])
def search_audit_log(
    action: str | None = Query(None, description="Action or action prefix, e.g. 'auth.'"),
    actor: str | None = Query(None, description="Part of the actor's email"),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    params: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    _admin=Depends(require_role(Role.ADMIN)),
):
    items, total = service.search(db, params, action, actor, date_from, date_to)
    return Page(items=items, total=total, page=params.page, size=params.size)
