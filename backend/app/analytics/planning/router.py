"""Workforce planning & forecasting API (FR-ANL-09…14).

HR and executives prepare workforce plans and read the forecast; only executives approve a
plan, because the business objectives are theirs (stakeholder 7).
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics.planning import service
from app.analytics.planning.schemas import Forecast, PlanIn, PlanOut
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

planners = require_role(Role.HR, Role.EXECUTIVE)
executives = require_role(Role.EXECUTIVE)


@router.get("/forecast", response_model=Forecast)
def forecast(department_id: int | None = None, plan_id: int | None = None,
             horizon: int | None = Query(None, ge=6, le=24),
             trend: bool = Query(False, description="Ignore the approved plan and continue the historical trend"),
             db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    return service.forecast(db, settings, user, department_id, plan_id, horizon, trend)


@router.get("/forecast.csv")
def forecast_csv(department_id: int | None = None, plan_id: int | None = None,
                 horizon: int | None = Query(None, ge=6, le=24), trend: bool = False, db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    filename, content = service.forecast_csv(db, settings, user, department_id, plan_id, horizon, trend)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/workforce-plans", response_model=list[PlanOut])
def list_plans(db: Session = Depends(get_db), _user=Depends(planners)):
    return service.list_plans(db)


@router.get("/workforce-plans/headcount-today", response_model=dict[int, int])
def headcount_today(db: Session = Depends(get_db), _user=Depends(planners)):
    """People employed today per department (own people), the starting point of department targets."""
    return service.headcount_today(db)


@router.post("/workforce-plans", response_model=PlanOut, status_code=201)
def create_plan(body: PlanIn, db: Session = Depends(get_db), user=Depends(planners)):
    return service.create_plan(db, user, body)


@router.get("/workforce-plans/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: int, db: Session = Depends(get_db), _user=Depends(planners)):
    return service.get_plan(db, plan_id)


@router.put("/workforce-plans/{plan_id}", response_model=PlanOut)
def update_plan(plan_id: int, body: PlanIn, db: Session = Depends(get_db), user=Depends(planners)):
    return service.update_plan(db, user, plan_id, body)


@router.post("/workforce-plans/{plan_id}/copy", response_model=PlanOut, status_code=201)
def copy_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    return service.copy_plan(db, user, plan_id)


@router.post("/workforce-plans/{plan_id}/approve", response_model=PlanOut)
def approve_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(executives)):
    return service.approve_plan(db, user, plan_id)


@router.delete("/workforce-plans/{plan_id}", status_code=204)
def delete_plan(plan_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    service.delete_plan(db, user, plan_id)
