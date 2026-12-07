"""Employee retention & attrition prediction API (FR-ANL-15…20).

The overview is for HR, executives and managers (aggregates); individual risks and retention actions
for HR and direct managers; training a model for HR. The service applies the privacy rules (AD-21).
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics.attrition import service
from app.analytics.attrition.schemas import (
    ActionIn,
    ActionOut,
    ActionUpdate,
    ModelRunOut,
    PeoplePage,
    PersonRiskDetail,
    RiskOverview,
)
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics/attrition", tags=["analytics"])

readers = require_role(Role.HR, Role.EXECUTIVE, Role.MANAGER)
planners = require_role(Role.HR, Role.EXECUTIVE)
people_viewers = require_role(Role.HR, Role.MANAGER)
hr_only = require_role(Role.HR)


@router.get("", response_model=RiskOverview)
def overview(department_id: int | None = None, db: Session = Depends(get_db),
             settings: Settings = Depends(get_app_settings), user=Depends(readers)):
    return service.overview(db, settings, user, department_id)


@router.get(".csv")
def overview_csv(department_id: int | None = None, db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    filename, content = service.overview_csv(db, settings, user, department_id)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/people", response_model=PeoplePage)
def people(department_id: int | None = None, level: str | None = Query(None, pattern="^(low|medium|high)$"),
           q: str | None = None, page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
           db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), user=Depends(people_viewers)):
    return service.people(db, settings, user, department_id, level, q, page, size)


@router.get("/people/{employee_id}", response_model=PersonRiskDetail)
def person(employee_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           user=Depends(people_viewers)):
    return service.person(db, settings, user, employee_id)


@router.get("/models", response_model=list[ModelRunOut])
def list_runs(db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), _user=Depends(planners)):
    return service.list_runs(db, settings)


@router.post("/models", response_model=ModelRunOut, status_code=201)
def train(db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), user=Depends(hr_only)):
    """Run the attrition pipeline on today's data; the new model replaces the active one."""
    return service.train(db, settings, user)


@router.get("/actions", response_model=list[ActionOut])
def list_actions(status: str | None = Query(None, pattern="^(planned|done|cancelled)$"), db: Session = Depends(get_db),
                 user=Depends(people_viewers)):
    return service.list_actions(db, user, status)


@router.post("/actions", response_model=ActionOut, status_code=201)
def plan_action(body: ActionIn, db: Session = Depends(get_db), user=Depends(people_viewers)):
    return service.plan_action(db, user, body)


@router.patch("/actions/{action_id}", response_model=ActionOut)
def update_action(action_id: int, body: ActionUpdate, db: Session = Depends(get_db), user=Depends(people_viewers)):
    return service.update_action(db, user, action_id, body)
