"""Attendance and work arrangement API (FR-CORE-07, FR-CORE-09)."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.core_hr.attendance import service
from app.core_hr.attendance.schemas import (
    ArrangementIn,
    ArrangementOut,
    AttendanceCorrection,
    AttendanceDay,
    AttendanceMonth,
    TodayStatus,
)
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(tags=["attendance"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


def _year(year: int | None = Query(None, ge=2000, le=2100)) -> int:
    return year or date.today().year


def _month(month: int | None = Query(None, ge=1, le=12)) -> int:
    return month or date.today().month


@router.get("/api/attendance/today", response_model=TodayStatus)
def today(db: Session = Depends(get_db), user=Depends(staff), settings: Settings = Depends(get_app_settings)):
    return service.today(db, settings, user)


@router.post("/api/attendance/check-in", response_model=TodayStatus)
def check_in(db: Session = Depends(get_db), user=Depends(staff), settings: Settings = Depends(get_app_settings)):
    return service.check_in(db, settings, user)


@router.post("/api/attendance/check-out", response_model=TodayStatus)
def check_out(db: Session = Depends(get_db), user=Depends(staff), settings: Settings = Depends(get_app_settings)):
    return service.check_out(db, settings, user)


@router.get("/api/attendance/employees/{employee_id}", response_model=AttendanceMonth)
def month_report(employee_id: int, year: int = Depends(_year), month: int = Depends(_month),
                 db: Session = Depends(get_db), user=Depends(staff), settings: Settings = Depends(get_app_settings)):
    return service.month_report(db, settings, user, employee_id, year, month)


@router.put("/api/attendance/employees/{employee_id}/{work_date}", response_model=AttendanceDay)
def correct_day(employee_id: int, work_date: date, body: AttendanceCorrection, db: Session = Depends(get_db),
                hr=Depends(hr_only), settings: Settings = Depends(get_app_settings)):
    return service.correct(db, settings, hr, employee_id, work_date, body.check_in, body.check_out, body.note)


@router.get("/api/work-arrangements/{employee_id}", response_model=ArrangementOut)
def get_arrangement(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return ArrangementOut(employee_id=employee_id, arrangement=service.get_arrangement(db, user, employee_id))


@router.put("/api/work-arrangements/{employee_id}", response_model=ArrangementOut)
def set_arrangement(employee_id: int, body: ArrangementIn, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return ArrangementOut(employee_id=employee_id,
                          arrangement=service.set_arrangement(db, hr, employee_id, body.arrangement))
