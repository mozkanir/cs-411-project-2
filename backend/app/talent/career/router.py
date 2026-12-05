"""Career & succession planning API (FR-TAL-16, FR-TAL-17, FR-TAL-18)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.career import service
from app.talent.career.schemas import (
    CareerView,
    CriticalIn,
    CriticalOut,
    NineBoxEntry,
    PathIn,
    PathOut,
    PotentialIn,
    SuccessorIn,
)

router = APIRouter(tags=["career"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)
succession_readers = require_role(Role.HR, Role.EXECUTIVE)


@router.get("/api/career-paths", response_model=list[PathOut])
def list_paths(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_paths(db)


@router.post("/api/career-paths", response_model=PathOut, status_code=201)
def create_path(body: PathIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.create_path(db, user, body)


@router.put("/api/career-paths/{path_id}", response_model=PathOut)
def replace_path(path_id: int, body: PathIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.replace_path(db, user, path_id, body)


@router.delete("/api/career-paths/{path_id}", status_code=204)
def delete_path(path_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    service.delete_path(db, user, path_id)


@router.get("/api/career/me", response_model=CareerView)
def career_view(employee_id: int | None = None, db: Session = Depends(get_db), user=Depends(staff)):
    return service.career_view(db, user, employee_id)


@router.get("/api/talent-review", response_model=list[NineBoxEntry])
def nine_box(department_id: int | None = None, db: Session = Depends(get_db),
             settings: Settings = Depends(get_app_settings),
             user=Depends(require_role(Role.MANAGER, Role.HR, Role.EXECUTIVE))):
    return service.nine_box(db, settings, user, department_id)


@router.post("/api/talent-review/{employee_id}/potential", response_model=NineBoxEntry)
def rate_potential(employee_id: int, body: PotentialIn, db: Session = Depends(get_db),
                   settings: Settings = Depends(get_app_settings),
                   user=Depends(require_role(Role.MANAGER, Role.HR))):
    return service.rate_potential(db, settings, user, employee_id, body)


@router.get("/api/succession", response_model=list[CriticalOut])
def succession_plan(db: Session = Depends(get_db), _user=Depends(succession_readers)):
    return service.succession_plan(db)


@router.post("/api/succession", response_model=CriticalOut, status_code=201)
def mark_critical(body: CriticalIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.mark_critical(db, user, body.position_id, body.reason)


@router.delete("/api/succession/{critical_id}", status_code=204)
def unmark_critical(critical_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    service.unmark_critical(db, user, critical_id)


@router.post("/api/succession/{critical_id}/successors", response_model=CriticalOut)
def nominate(critical_id: int, body: SuccessorIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.nominate(db, user, critical_id, body)


@router.delete("/api/successors/{successor_id}", response_model=CriticalOut)
def remove_successor(successor_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.remove_successor(db, user, successor_id)
