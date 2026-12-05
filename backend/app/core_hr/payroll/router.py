"""Payroll API (FR-CORE-10, FR-CORE-11, FR-CORE-12).

Payroll specialists manage components and runs. Every employee can read their own
payslips once the run is approved.
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.core_hr.payroll import service
from app.core_hr.payroll.schemas import (
    ComponentCreate,
    ComponentOut,
    PayslipOut,
    PayslipSummary,
    RunCreate,
    RunOut,
)
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/payroll", tags=["payroll"])

staff = require_role(*INTERNAL_ROLES)
payroll_only = require_role(Role.PAYROLL)


# ---------- Components ----------

@router.get("/components", response_model=list[ComponentOut])
def list_components(employee_id: int = Query(...), db: Session = Depends(get_db), _user=Depends(payroll_only)):
    return service.components(db, employee_id)


@router.post("/components", response_model=ComponentOut, status_code=201)
def add_component(body: ComponentCreate, db: Session = Depends(get_db), user=Depends(payroll_only)):
    return service.add_component(db, user, body)


@router.delete("/components/{component_id}", status_code=204)
def delete_component(component_id: int, db: Session = Depends(get_db), user=Depends(payroll_only)):
    service.delete_component(db, user, component_id)


# ---------- Runs ----------

@router.get("/runs", response_model=list[RunOut])
def list_runs(db: Session = Depends(get_db), _user=Depends(payroll_only)):
    return service.list_runs(db)


@router.post("/runs", response_model=RunOut, status_code=201)
def create_run(body: RunCreate, db: Session = Depends(get_db), user=Depends(payroll_only),
               settings: Settings = Depends(get_app_settings)):
    return service.create_run(db, settings, user, body.year, body.month)


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, db: Session = Depends(get_db), _user=Depends(payroll_only)):
    return service.get_run(db, run_id)


@router.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: int, db: Session = Depends(get_db), user=Depends(payroll_only)):
    service.delete_run(db, user, run_id)


@router.post("/runs/{run_id}/recalculate", response_model=RunOut)
def recalculate(run_id: int, db: Session = Depends(get_db), user=Depends(payroll_only),
                settings: Settings = Depends(get_app_settings)):
    return service.recalculate(db, settings, user, run_id)


@router.post("/runs/{run_id}/approve", response_model=RunOut)
def approve(run_id: int, db: Session = Depends(get_db), user=Depends(payroll_only)):
    return service.approve(db, user, run_id)


@router.get("/runs/{run_id}/payslips", response_model=Page[PayslipSummary])
def run_payslips(run_id: int, q: str | None = Query(None, max_length=100), params: PageParams = Depends(page_params),
                 db: Session = Depends(get_db), user=Depends(payroll_only)):
    items, total = service.run_payslips(db, user, run_id, params, q)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.get("/runs/{run_id}/statutory.csv")
def statutory_report(run_id: int, db: Session = Depends(get_db), user=Depends(payroll_only)):
    filename, content = service.statutory_csv(db, user, run_id)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------- Payslips ----------

@router.get("/payslips/me", response_model=list[PayslipSummary])
def my_payslips(db: Session = Depends(get_db), user=Depends(staff)):
    return service.my_payslips(db, user)


@router.get("/payslips/{payslip_id}", response_model=PayslipOut)
def get_payslip(payslip_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.payslip(db, user, payslip_id)
