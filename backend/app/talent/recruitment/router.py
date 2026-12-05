"""Recruitment & applicant tracking API (FR-TAL-01…06, FR-TAL-16).

The two ``/api/careers/postings`` GET endpoints are public (NFR-SEC-05): they need no
sign-in and return only published external postings. Everything else needs a role.
"""

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import get_current_user, require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.recruitment import service
from app.talent.recruitment.schemas import (
    ApplicationDetail,
    ApplicationSummary,
    Decision,
    HireRequest,
    HireResult,
    InternalApplication,
    InterviewCreate,
    Interviewer,
    InterviewOut,
    MyApplication,
    MyScorecard,
    PostingCreate,
    PostingOut,
    PostingUpdate,
    PublicPostingOut,
    RecruitmentSettings,
    RequisitionCreate,
    RequisitionOut,
    ScorecardSubmit,
    StageMove,
)

router = APIRouter(tags=["recruitment"])

staff = require_role(*INTERNAL_ROLES)
requesters = require_role(Role.MANAGER, Role.HR)
recruiting = require_role(Role.RECRUITER, Role.HR)
hr_only = require_role(Role.HR)
candidates = require_role(Role.CANDIDATE)
employees_only = require_role(Role.EMPLOYEE)


@router.get("/api/recruitment/settings", response_model=RecruitmentSettings)
def recruitment_settings(settings: Settings = Depends(get_app_settings), _user=Depends(get_current_user)):
    return service.recruitment_settings(settings)


# ---------- Requisitions ----------

@router.get("/api/requisitions", response_model=Page[RequisitionOut])
def list_requisitions(status: str | None = Query(None, pattern="^(pending|approved|rejected|closed)$"),
                      mine: bool = False, params: PageParams = Depends(page_params),
                      db: Session = Depends(get_db), user=Depends(require_role(Role.MANAGER, Role.HR,
                                                                               Role.RECRUITER))):
    items, total = service.list_requisitions(db, user, params, status, mine)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("/api/requisitions", response_model=RequisitionOut, status_code=201)
def create_requisition(body: RequisitionCreate, db: Session = Depends(get_db), user=Depends(requesters)):
    return service.create_requisition(db, user, body)


@router.get("/api/requisitions/{requisition_id}", response_model=RequisitionOut)
def get_requisition(requisition_id: int, db: Session = Depends(get_db),
                    user=Depends(require_role(Role.MANAGER, Role.HR, Role.RECRUITER))):
    return service.get_requisition(db, user, requisition_id)


@router.post("/api/requisitions/{requisition_id}/approve", response_model=RequisitionOut)
def approve_requisition(requisition_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.decide_requisition(db, user, requisition_id, True, body.note)


@router.post("/api/requisitions/{requisition_id}/reject", response_model=RequisitionOut)
def reject_requisition(requisition_id: int, body: Decision, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.decide_requisition(db, user, requisition_id, False, body.note)


@router.post("/api/requisitions/{requisition_id}/posting", response_model=PostingOut, status_code=201)
def publish_posting(requisition_id: int, body: PostingCreate, db: Session = Depends(get_db),
                    user=Depends(recruiting)):
    return service.publish_posting(db, user, requisition_id, body)


# ---------- Postings ----------

@router.get("/api/careers/postings", response_model=list[PublicPostingOut])
def public_postings(q: str | None = Query(None, max_length=100), db: Session = Depends(get_db)):
    """Public: the careers page (no sign-in)."""
    return service.public_postings(db, q)


@router.get("/api/careers/postings/{posting_id}", response_model=PublicPostingOut)
def public_posting(posting_id: int, db: Session = Depends(get_db)):
    """Public: one open external posting (no sign-in)."""
    return service.public_posting(db, posting_id)


@router.post("/api/careers/postings/{posting_id}/apply", response_model=MyApplication, status_code=201)
async def apply(posting_id: int, cv: UploadFile | None = File(None), phone: str | None = Form(None, max_length=40),
                cover_letter: str | None = Form(None, max_length=5000), skills: str | None = Form(None),
                db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                user=Depends(candidates)):
    upload = (cv.filename or "cv", cv.content_type or "", await cv.read()) if cv else None
    return service.apply_external(db, settings, user, posting_id, phone, cover_letter, skills, upload)


@router.get("/api/postings", response_model=Page[PostingOut])
def list_postings(status: str | None = Query(None, pattern="^(published|closed)$"),
                  params: PageParams = Depends(page_params), db: Session = Depends(get_db),
                  _user=Depends(recruiting)):
    items, total = service.list_postings(db, params, status)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.get("/api/postings/internal", response_model=list[PostingOut])
def internal_postings(q: str | None = Query(None, max_length=100), db: Session = Depends(get_db),
                      user=Depends(employees_only)):
    return service.internal_postings(db, user, q)


@router.get("/api/postings/{posting_id}", response_model=PostingOut)
def get_posting(posting_id: int, db: Session = Depends(get_db), _user=Depends(recruiting)):
    return service.get_posting(db, posting_id)


@router.patch("/api/postings/{posting_id}", response_model=PostingOut)
def update_posting(posting_id: int, body: PostingUpdate, db: Session = Depends(get_db), user=Depends(recruiting)):
    return service.update_posting(db, user, posting_id, body.model_dump(exclude_unset=True))


@router.post("/api/postings/{posting_id}/close", response_model=PostingOut)
def close_posting(posting_id: int, db: Session = Depends(get_db), user=Depends(recruiting)):
    return service.close_posting(db, user, posting_id)


@router.post("/api/postings/{posting_id}/apply", response_model=MyApplication, status_code=201)
def apply_internal(posting_id: int, body: InternalApplication, db: Session = Depends(get_db),
                   user=Depends(employees_only)):
    return service.apply_internal(db, user, posting_id, body.cover_letter)


# ---------- Applications ----------

@router.get("/api/applications", response_model=Page[ApplicationSummary])
def list_applications(posting_id: int | None = None, stage: str | None = Query(None, max_length=30),
                      min_score: float | None = Query(None, ge=0, le=100), q: str | None = Query(None, max_length=100),
                      sort: str = Query("score", pattern="^(score|newest|name)$"),
                      params: PageParams = Depends(page_params), db: Session = Depends(get_db),
                      _user=Depends(recruiting)):
    items, total = service.list_applications(db, params, posting_id, stage, min_score, q, sort)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.get("/api/applications/mine", response_model=list[MyApplication])
def my_applications(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return service.my_applications(db, user)


@router.post("/api/applications/anonymize")
def anonymize(db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), user=Depends(hr_only)):
    return {"anonymized": service.anonymize_expired(db, settings, user)}


@router.get("/api/applications/{application_id}", response_model=ApplicationDetail)
def application_detail(application_id: int, db: Session = Depends(get_db),
                       settings: Settings = Depends(get_app_settings), _user=Depends(recruiting)):
    return service.application_detail(db, settings, application_id)


@router.get("/api/applications/{application_id}/cv")
def download_cv(application_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                user=Depends(recruiting)):
    application, path = service.cv_file(db, settings, user, application_id)
    return FileResponse(path, media_type=application.cv_content_type, filename=application.cv_filename)


@router.post("/api/applications/{application_id}/stage", response_model=ApplicationDetail)
def move_stage(application_id: int, body: StageMove, db: Session = Depends(get_db),
               settings: Settings = Depends(get_app_settings), user=Depends(recruiting)):
    return service.move_stage(db, settings, user, application_id, body.stage, body.note)


@router.post("/api/applications/{application_id}/interviews", response_model=InterviewOut, status_code=201)
def schedule_interview(application_id: int, body: InterviewCreate, db: Session = Depends(get_db),
                       settings: Settings = Depends(get_app_settings), user=Depends(recruiting)):
    return service.schedule_interview(db, settings, user, application_id, body)


@router.post("/api/applications/{application_id}/hire", response_model=HireResult, status_code=201)
def hire(application_id: int, body: HireRequest, db: Session = Depends(get_db),
         settings: Settings = Depends(get_app_settings), user=Depends(recruiting)):
    return service.hire(db, settings, user, application_id, body)


# ---------- Interviews ----------

@router.get("/api/recruitment/interviewers", response_model=list[Interviewer])
def interviewer_options(q: str | None = Query(None, max_length=100), db: Session = Depends(get_db),
                        _user=Depends(recruiting)):
    return service.interviewer_options(db, q)


@router.get("/api/interviews/mine", response_model=list[MyScorecard])
def my_interviews(db: Session = Depends(get_db), user=Depends(staff)):
    return service.my_scorecards(db, user)


@router.post("/api/interviews/{interview_id}/scorecard", response_model=MyScorecard)
def submit_scorecard(interview_id: int, body: ScorecardSubmit, db: Session = Depends(get_db),
                     settings: Settings = Depends(get_app_settings), user=Depends(staff)):
    return service.submit_scorecard(db, settings, user, interview_id, body)


@router.post("/api/interviews/{interview_id}/cancel", response_model=InterviewOut)
def cancel_interview(interview_id: int, db: Session = Depends(get_db), user=Depends(recruiting)):
    return service.cancel_interview(db, user, interview_id)
