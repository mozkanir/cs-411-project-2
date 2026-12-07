"""Skills & talent intelligence API (FR-ANL-21…26).

The overview and the competency detail are for HR, executives and managers (aggregates; names only
for HR and direct managers); the bench of roles for HR and executives; matches, a person's
opportunities and role suggestions for HR and direct managers; skill targets are set by HR and
executives. The service applies the privacy rules (AD-17, AD-21, NFR-PRV-10).
"""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.analytics.skills import service
from app.analytics.skills.schemas import (
    CompetencyDetail,
    PersonSkills,
    RoleBench,
    RoleMatches,
    SkillsOverview,
    SuggestionIn,
    SuggestionOut,
    TargetIn,
    TargetOut,
)
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics/skills", tags=["analytics"])

readers = require_role(Role.HR, Role.EXECUTIVE, Role.MANAGER)
planners = require_role(Role.HR, Role.EXECUTIVE)
people_viewers = require_role(Role.HR, Role.MANAGER)


@router.get("", response_model=SkillsOverview)
def overview(department_id: int | None = None, db: Session = Depends(get_db),
             settings: Settings = Depends(get_app_settings), user=Depends(readers)):
    return service.overview(db, settings, user, department_id)


@router.get(".csv")
def overview_csv(department_id: int | None = None, db: Session = Depends(get_db),
                 settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    filename, content = service.overview_csv(db, settings, user, department_id)
    return Response(content, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/competencies/{competency_id}", response_model=CompetencyDetail)
def competency(competency_id: int, department_id: int | None = None, db: Session = Depends(get_db),
               settings: Settings = Depends(get_app_settings), user=Depends(readers)):
    return service.competency_detail(db, settings, user, competency_id, department_id)


@router.get("/roles", response_model=list[RoleBench])
def roles(department_id: int | None = None, only: str = Query("open", pattern="^(open|all)$"),
          db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), user=Depends(planners)):
    """Positions with the internal people ready for them: open, requested and critical roles by default."""
    return service.roles(db, settings, user, department_id, only)


@router.get("/roles/{position_id}/matches", response_model=RoleMatches)
def matches(position_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
            user=Depends(people_viewers)):
    return service.matches(db, settings, user, position_id)


@router.get("/people/{employee_id}", response_model=PersonSkills)
def person(employee_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           user=Depends(people_viewers)):
    return service.person(db, settings, user, employee_id)


@router.get("/targets", response_model=list[TargetOut])
def list_targets(db: Session = Depends(get_db), user=Depends(readers)):
    return service.list_targets(db, user)


@router.post("/targets", response_model=TargetOut, status_code=201)
def create_target(body: TargetIn, db: Session = Depends(get_db), user=Depends(planners)):
    return service.create_target(db, user, body)


@router.put("/targets/{target_id}", response_model=TargetOut)
def update_target(target_id: int, body: TargetIn, db: Session = Depends(get_db), user=Depends(planners)):
    return service.update_target(db, user, target_id, body)


@router.delete("/targets/{target_id}", status_code=204)
def delete_target(target_id: int, db: Session = Depends(get_db), user=Depends(planners)):
    service.delete_target(db, user, target_id)


@router.get("/suggestions", response_model=list[SuggestionOut])
def list_suggestions(db: Session = Depends(get_db), user=Depends(people_viewers)):
    return service.list_suggestions(db, user)


@router.post("/suggestions", response_model=SuggestionOut, status_code=201)
def suggest(body: SuggestionIn, db: Session = Depends(get_db), user=Depends(people_viewers)):
    return service.suggest(db, user, body)
