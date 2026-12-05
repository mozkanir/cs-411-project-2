"""Organization API (FR-CORE-04, FR-CORE-05, FR-CORE-06).

- Everyone inside the company can read the organization structure.
  Candidates are external and cannot.
- Only HR can change it.
- The headcount report is for HR and executives.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core_hr.organization import service
from app.core_hr.organization.schemas import (
    DepartmentCreate,
    DepartmentNode,
    DepartmentOut,
    DepartmentUpdate,
    HeadcountReport,
    PositionCreate,
    PositionOut,
    PositionUpdate,
)
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(tags=["organization"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)
hr_or_executive = require_role(Role.HR, Role.EXECUTIVE)


# ---------- Departments ----------

@router.get("/api/departments", response_model=list[DepartmentOut])
def list_departments(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_departments(db)


@router.get("/api/departments/tree", response_model=list[DepartmentNode])
def organization_chart(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.organization_tree(db)


@router.post("/api/departments", response_model=DepartmentOut, status_code=201)
def create_department(body: DepartmentCreate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.create_department(db, hr, body.name, body.code, body.description, body.parent_id)


@router.get("/api/departments/{department_id}", response_model=DepartmentOut)
def get_department(department_id: int, db: Session = Depends(get_db), _user=Depends(staff)):
    return service.get_department(db, department_id)


@router.patch("/api/departments/{department_id}", response_model=DepartmentOut)
def update_department(department_id: int, body: DepartmentUpdate, db: Session = Depends(get_db),
                      hr=Depends(hr_only)):
    return service.update_department(db, hr, department_id, body.model_dump(exclude_unset=True))


@router.delete("/api/departments/{department_id}", status_code=204)
def delete_department(department_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    service.delete_department(db, hr, department_id)


# ---------- Positions ----------

@router.get("/api/positions", response_model=list[PositionOut])
def list_positions(department_id: int | None = Query(None), db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_positions(db, department_id)


@router.post("/api/positions", response_model=PositionOut, status_code=201)
def create_position(body: PositionCreate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.create_position(db, hr, body.title, body.department_id, body.grade,
                                   body.planned_headcount, body.description)


@router.get("/api/positions/{position_id}", response_model=PositionOut)
def get_position(position_id: int, db: Session = Depends(get_db), _user=Depends(staff)):
    return service.position_out(db, service.get_position(db, position_id))


@router.patch("/api/positions/{position_id}", response_model=PositionOut)
def update_position(position_id: int, body: PositionUpdate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.update_position(db, hr, position_id, body.model_dump(exclude_unset=True))


@router.delete("/api/positions/{position_id}", status_code=204)
def delete_position(position_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    service.delete_position(db, hr, position_id)


# ---------- Headcount ----------

@router.get("/api/organization/headcount", response_model=HeadcountReport)
def headcount(db: Session = Depends(get_db), _user=Depends(hr_or_executive)):
    return service.headcount_report(db)
