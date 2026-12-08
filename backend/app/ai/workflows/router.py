"""Workflow and document intake API (FR-AI-08…14).

Everyone inside the company starts workflows, follows their own and decides on those in their inbox. The service
checks who may see and decide a workflow. HR additionally sees all workflows and the definitions.
"""

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.ai.llm.dependencies import get_llm
from app.ai.llm.gateway import LLMGateway
from app.ai.workflows import intake, service
from app.ai.workflows.definitions import WorkflowCatalog
from app.ai.workflows.models import InstanceStatus
from app.ai.workflows.schemas import (
    Decision,
    DefinitionCheck,
    DefinitionFile,
    DefinitionText,
    DocumentOut,
    InboxItem,
    InstanceDetail,
    InstanceOut,
    SickNoteIn,
    StartWorkflow,
    WorkflowOut,
)
from app.config import Settings, get_app_settings
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/workflows", tags=["workflows"])
document_router = APIRouter(prefix="/api/intake-documents", tags=["document intake"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


def get_catalog(request: Request) -> WorkflowCatalog:
    return request.app.state.workflows


# ---------- Definitions ----------

@router.get("", response_model=list[WorkflowOut])
def startable(catalog: WorkflowCatalog = Depends(get_catalog), user=Depends(staff)):
    """The workflows the user can start, with their forms."""
    return service.startable(catalog, user)


@router.get("/definitions", response_model=list[DefinitionFile])
def definitions(catalog: WorkflowCatalog = Depends(get_catalog), hr=Depends(hr_only)):
    return service.definition_files(catalog, hr)


@router.post("/definitions/check", response_model=DefinitionCheck)
def check_definition(body: DefinitionText, hr=Depends(hr_only)):
    """Check a YAML text; nothing is saved. Definitions are files that are installed with the application."""
    return service.check_definition(hr, body.source)


# ---------- Running workflows ----------

@router.get("/inbox", response_model=list[InboxItem])
def inbox(db: Session = Depends(get_db), user=Depends(staff)):
    return service.inbox(db, user)


@router.get("/instances", response_model=Page[InstanceOut])
def instances(scope: str = Query("mine", pattern="^(mine|all)$"), status: InstanceStatus | None = None,
              workflow: str | None = Query(None, max_length=40), params: PageParams = Depends(page_params),
              db: Session = Depends(get_db), user=Depends(staff)):
    items, total = service.search(db, user, params, scope, status, workflow)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("/instances", response_model=InstanceDetail, status_code=201)
def start(body: StartWorkflow, db: Session = Depends(get_db), catalog: WorkflowCatalog = Depends(get_catalog),
          user=Depends(staff)):
    return service.start(db, catalog, user, body.workflow, body.data)


@router.get("/instances/{instance_id}", response_model=InstanceDetail)
def instance(instance_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.detail(db, user, instance_id)


@router.post("/instances/{instance_id}/cancel", response_model=InstanceDetail)
def cancel(instance_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.cancel(db, user, instance_id)


@router.post("/instances/{instance_id}/retry", response_model=InstanceDetail)
def retry(instance_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.retry(db, hr, instance_id)


@router.post("/steps/{step_id}/approve", response_model=InstanceDetail)
def approve(step_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, step_id, True, body.comment)


@router.post("/steps/{step_id}/reject", response_model=InstanceDetail)
def reject(step_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(staff)):
    return service.decide(db, user, step_id, False, body.comment)


# ---------- Documents (FR-AI-13) ----------

@document_router.get("", response_model=list[DocumentOut])
def my_documents(db: Session = Depends(get_db), user=Depends(staff)):
    return intake.mine(db, user)


@document_router.post("", response_model=DocumentOut, status_code=201)
def upload(file: UploadFile = File(...), db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           llm: LLMGateway = Depends(get_llm), user=Depends(staff)):
    """A medical report as PDF, text or photo. The answer contains the fields for the person to check."""
    content = file.file.read(settings.app.max_upload_mb * 1024 * 1024 + 1)
    return intake.upload(db, settings, llm, user, file.filename or "document", content)


@document_router.post("/{document_id}/verify", response_model=DocumentOut)
def verify(document_id: int, body: SickNoteIn, db: Session = Depends(get_db), user=Depends(staff)):
    """The owner confirms the (corrected) fields; the workflow starts."""
    return intake.verify(db, user, document_id, body)


@document_router.delete("/{document_id}", status_code=204)
def discard(document_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
            user=Depends(staff)):
    intake.discard(db, settings, user, document_id)


@document_router.get("/{document_id}/file")
def download(document_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
             user=Depends(staff)):
    document, path = intake.file(db, settings, user, document_id)
    return FileResponse(path, media_type=document.media_type, filename=document.filename,
                        headers={"X-Content-Type-Options": "nosniff"})
