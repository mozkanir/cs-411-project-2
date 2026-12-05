"""General HR requests (FR-CORE-14)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core_hr.requests import service
from app.core_hr.requests.schemas import HRRequestCreate, HRRequestOut, Resolution
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/hr-requests", tags=["hr requests"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


@router.get("", response_model=Page[HRRequestOut])
def list_requests(status: str | None = Query(None, pattern="^(active|open|in_progress|completed|rejected|cancelled)$"),
                  mine: bool = False, params: PageParams = Depends(page_params),
                  db: Session = Depends(get_db), user=Depends(staff)):
    items, total = service.search(db, user, params, status, mine)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("", response_model=HRRequestOut, status_code=201)
def submit(body: HRRequestCreate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.submit(db, user, body)


@router.get("/{request_id}", response_model=HRRequestOut)
def get_request(request_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.get(db, user, request_id)


@router.post("/{request_id}/start", response_model=HRRequestOut)
def start(request_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.start(db, user, request_id)


@router.post("/{request_id}/complete", response_model=HRRequestOut)
def complete(request_id: int, body: Resolution, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.resolve(db, user, request_id, True, body.response)


@router.post("/{request_id}/reject", response_model=HRRequestOut)
def reject(request_id: int, body: Resolution, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.resolve(db, user, request_id, False, body.response)


@router.post("/{request_id}/cancel", response_model=HRRequestOut)
def cancel(request_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.cancel(db, user, request_id)
