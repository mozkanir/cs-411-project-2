"""Competency catalog API (FR-TAL-13)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.competencies import service
from app.talent.competencies.schemas import CompetencyCreate, CompetencyOut, CompetencyUpdate, LevelList, LevelOut

router = APIRouter(prefix="/api/competencies", tags=["competencies"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


@router.get("", response_model=list[CompetencyOut])
def list_competencies(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_competencies(db)


@router.post("", response_model=CompetencyOut, status_code=201)
def create(body: CompetencyCreate, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.create(db, user, body)


@router.patch("/{competency_id}", response_model=CompetencyOut)
def update(competency_id: int, body: CompetencyUpdate, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.update(db, user, competency_id, body.model_dump(exclude_unset=True))


@router.delete("/{competency_id}", status_code=204)
def delete(competency_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    service.delete(db, user, competency_id)


@router.get("/positions/{position_id}", response_model=list[LevelOut])
def position_requirements(position_id: int, db: Session = Depends(get_db), _user=Depends(staff)):
    return service.position_requirements(db, position_id)


@router.put("/positions/{position_id}", response_model=list[LevelOut])
def set_position_requirements(position_id: int, body: LevelList, db: Session = Depends(get_db),
                              user=Depends(hr_only)):
    return service.set_position_requirements(db, user, position_id, body.items)


@router.get("/employees/{employee_id}", response_model=list[LevelOut])
def employee_profile(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.employee_profile(db, user, employee_id)


@router.put("/employees/{employee_id}", response_model=list[LevelOut])
def assess(employee_id: int, body: LevelList, db: Session = Depends(get_db), user=Depends(staff)):
    return service.assess(db, user, employee_id, body.items)
