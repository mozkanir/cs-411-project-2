"""My team (FR-CORE-15). Anyone with direct reports is a manager here, whatever their roles."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.core_hr.team import service
from app.core_hr.team.schemas import Team
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES

router = APIRouter(prefix="/api/team", tags=["team"])


@router.get("", response_model=Team)
def my_team(db: Session = Depends(get_db), user=Depends(require_role(*INTERNAL_ROLES)),
            settings: Settings = Depends(get_app_settings)):
    return service.my_team(db, settings, user)
