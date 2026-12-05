"""Leave API (FR-CORE-08, FR-CORE-09)."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.leave import service
from app.core_hr.leave.models import LeaveStatus
from app.core_hr.leave.schemas import (
    LeaveBalance,
    LeaveDecision,
    LeaveRequestCreate,
    LeaveRequestOut,
    LeaveTypeCreate,
    LeaveTypeOut,
    LeaveTypeUpdate,
)
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/leave", tags=["leave"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


def _year(year: int | None = Query(None, ge=2000, le=2100)) -> int:
    return year or date.today().year


# ---------- Types ----------

@router.get("/types", response_model=list[LeaveTypeOut])
def list_types(include_inactive: bool = False, db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_types(db, include_inactive)


@router.post("/types", response_model=LeaveTypeOut, status_code=201)
def create_type(body: LeaveTypeCreate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.create_type(db, hr, body.code, body.name, body.annual_days, body.paid)


@router.patch("/types/{type_id}", response_model=LeaveTypeOut)
def update_type(type_id: int, body: LeaveTypeUpdate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.update_type(db, hr, type_id, body.model_dump(exclude_unset=True))


# ---------- Balances ----------

@router.get("/balances/me", response_model=list[LeaveBalance])
def my_balances(year: int = Depends(_year), db: Session = Depends(get_db), user=Depends(staff)):
    return service.balances(db, user, employees.get_own(db, user).id, year)


@router.get("/balances/{employee_id}", response_model=list[LeaveBalance])
def balances(employee_id: int, year: int = Depends(_year), db: Session = Depends(get_db), user=Depends(staff)):
    return service.balances(db, user, employee_id, year)


# ---------- Requests ----------

@router.get("/requests", response_model=Page[LeaveRequestOut])
def list_requests(
    status: LeaveStatus | None = None,
    employee_id: int | None = None,
    mine: bool = False,
    params: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    user=Depends(staff),
):
    items, total = service.search(db, user, params, status, employee_id, mine)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("/requests", response_model=LeaveRequestOut, status_code=201)
def submit(body: LeaveRequestCreate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.submit(db, user, body)


@router.post("/requests/{request_id}/approve", response_model=LeaveRequestOut)
def approve(request_id: int, body: LeaveDecision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, request_id, True, body.note)


@router.post("/requests/{request_id}/reject", response_model=LeaveRequestOut)
def reject(request_id: int, body: LeaveDecision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, request_id, False, body.note)


@router.post("/requests/{request_id}/cancel", response_model=LeaveRequestOut)
def cancel(request_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.cancel(db, user, request_id)
