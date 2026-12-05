"""Onboarding & offboarding API (FR-TAL-07, FR-TAL-08)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.onboarding import service
from app.talent.onboarding.schemas import (
    ChecklistCreate,
    ChecklistDetail,
    ChecklistOut,
    OnboardingSummary,
    TaskOut,
    TemplateIn,
    TemplateOut,
)

router = APIRouter(tags=["onboarding"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


@router.get("/api/checklist-templates", response_model=list[TemplateOut])
def list_templates(db: Session = Depends(get_db), _user=Depends(hr_only)):
    return service.list_templates(db)


@router.post("/api/checklist-templates", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.create_template(db, user, body)


@router.put("/api/checklist-templates/{template_id}", response_model=TemplateOut)
def replace_template(template_id: int, body: TemplateIn, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.replace_template(db, user, template_id, body)


@router.get("/api/checklists", response_model=Page[ChecklistOut])
def list_checklists(kind: str | None = Query(None, pattern="^(onboarding|offboarding)$"),
                    status: str | None = Query(None, pattern="^(open|completed)$"),
                    params: PageParams = Depends(page_params), db: Session = Depends(get_db), user=Depends(staff)):
    items, total = service.list_checklists(db, user, params, kind, status)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("/api/checklists", response_model=ChecklistDetail, status_code=201)
def create_checklist(body: ChecklistCreate, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.create_manually(db, user, body.employee_id, body.kind, body.start_date)


@router.get("/api/checklists/summary", response_model=OnboardingSummary)
def summary(db: Session = Depends(get_db), _user=Depends(hr_only)):
    return service.summary(db)


@router.get("/api/checklists/{checklist_id}", response_model=ChecklistDetail)
def get_checklist(checklist_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.get_checklist(db, user, checklist_id)


@router.get("/api/checklist-tasks/mine", response_model=list[TaskOut])
def my_tasks(include_done: bool = False, db: Session = Depends(get_db), user=Depends(staff)):
    return service.my_tasks(db, user, include_done)


@router.post("/api/checklist-tasks/{task_id}/complete", response_model=TaskOut)
def complete(task_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.set_done(db, user, task_id, True)


@router.post("/api/checklist-tasks/{task_id}/reopen", response_model=TaskOut)
def reopen(task_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.set_done(db, user, task_id, False)
