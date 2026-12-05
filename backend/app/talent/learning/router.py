"""Learning & development API (FR-TAL-14, FR-TAL-15)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.learning import service
from app.talent.learning.schemas import Decision, EnrollmentOut, EnrollmentRequest, GapReport, ProgramIn, ProgramOut

router = APIRouter(tags=["learning"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


@router.get("/api/trainings", response_model=list[ProgramOut])
def list_programs(status: str | None = Query(None, pattern="^(open|closed)$"), db: Session = Depends(get_db),
                  user=Depends(staff)):
    return service.list_programs(db, user, status)


@router.post("/api/trainings", response_model=ProgramOut, status_code=201)
def create_program(body: ProgramIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.create_program(db, user, body)


@router.put("/api/trainings/{program_id}", response_model=ProgramOut)
def update_program(program_id: int, body: ProgramIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.update_program(db, user, program_id, body)


@router.post("/api/trainings/{program_id}/enroll", response_model=EnrollmentOut, status_code=201)
def enroll(program_id: int, body: EnrollmentRequest, db: Session = Depends(get_db),
           user=Depends(require_role(Role.EMPLOYEE))):
    return service.enroll(db, user, program_id, body.note)


@router.get("/api/enrollments", response_model=list[EnrollmentOut])
def list_enrollments(scope: str = Query("mine", pattern="^(mine|approvals|all)$"), program_id: int | None = None,
                     status: str | None = Query(None, pattern="^(requested|approved|rejected|completed|cancelled)$"),
                     db: Session = Depends(get_db), user=Depends(staff)):
    return service.list_enrollments(db, user, scope, program_id, status)


@router.post("/api/enrollments/{enrollment_id}/approve", response_model=EnrollmentOut)
def approve(enrollment_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, enrollment_id, True, body.note)


@router.post("/api/enrollments/{enrollment_id}/reject", response_model=EnrollmentOut)
def reject(enrollment_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, enrollment_id, False, body.note)


@router.post("/api/enrollments/{enrollment_id}/complete", response_model=EnrollmentOut)
def complete(enrollment_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.complete(db, user, enrollment_id)


@router.post("/api/enrollments/{enrollment_id}/cancel", response_model=EnrollmentOut)
def cancel(enrollment_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.cancel(db, user, enrollment_id)


@router.get("/api/learning/gaps", response_model=GapReport)
def gap_report(employee_id: int | None = None, position_id: int | None = None, db: Session = Depends(get_db),
               user=Depends(staff)):
    return service.gap_report(db, user, employee_id, position_id)
