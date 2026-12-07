"""Recruitment & applicant tracking (FR-TAL-01…06, FR-TAL-16).

Flow: a manager opens a requisition → HR approves it → a recruiter publishes a posting
→ candidates (careers page) and employees (internal job board) apply → each application
gets a match score (AD-13) → recruiters move it through the pipeline, schedule
interviews and collect scorecards → the hire creates or moves the employee through the
Core HR service in one transaction (AD-9, NFR-REL-03).

Rules:
- the pipeline is a state machine (AD-14): an application only moves forward through the
  open stages in ``config.yaml``, can be rejected from any open stage, and is hired only
  from the last open stage with the hire action; ``hired`` and ``rejected`` are final;
- a requisition cannot ask for more seats than the position has free;
- nobody approves their own requisition;
- recruiters see applications but no Core HR salary data (NFR-PRV-05, enforced by Core HR);
  applicants see only their own applications, without scores, scorecards or notes;
- CV files are PDF or Word, limited in size and stored under random names (NFR-SEC-05);
- rejected applications are anonymized after the retention period (NFR-PRV-07).

Events: requisition.submitted, requisition.decided, application.submitted,
application.stage_changed, interview.scheduled, candidate.hired.
"""

import json
import uuid
from datetime import date, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.employees.schemas import EmployeeCreate
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import INTERNAL_ROLES, Role
from app.platform.users import service as users
from app.talent.competencies import service as competencies
from app.talent.competencies.schemas import LevelItem, LevelList
from app.talent.recruitment import repository as repo
from app.talent.recruitment import screening
from app.talent.recruitment.models import (
    FINAL_STAGES,
    HIRED,
    REJECTED,
    Application,
    Interview,
    InterviewStatus,
    JobPosting,
    JobRequisition,
    PostingStatus,
    RequisitionStatus,
    Scorecard,
    StageChange,
    Visibility,
)
from app.talent.recruitment.schemas import (
    ApplicationDetail,
    ApplicationFact,
    ApplicationSummary,
    HireRequest,
    HireResult,
    InterviewCreate,
    Interviewer,
    InterviewOut,
    MyApplication,
    MyScorecard,
    PostingCreate,
    PostingOut,
    PublicPostingOut,
    RecruitmentSettings,
    Requirement,
    RequisitionCreate,
    RequisitionFact,
    RequisitionOut,
    ScorecardOut,
    ScorecardSubmit,
    SkillMatch,
    StageChangeOut,
)

RECRUITING_ROLES = (Role.RECRUITER, Role.HR)
FIRST_STAGE = "applied"  # every pipeline starts here (validated in config.py)
EXTERNAL = (Visibility.EXTERNAL, Visibility.BOTH)
INTERNAL = (Visibility.INTERNAL, Visibility.BOTH)
CV_TYPES = {
    "application/pdf": ".pdf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}
STATUS_LABELS = {"applied": "Received", "screening": "In review", "interview": "Interview",
                 "offer": "Offer", HIRED: "Hired", REJECTED: "Not selected"}


# ---------- Pipeline state machine (AD-14) ----------

def open_stages(settings: Settings) -> list[str]:
    return settings.talent.pipeline_stages


def all_stages(settings: Settings) -> list[str]:
    return [*open_stages(settings), HIRED, REJECTED]


def next_stages(settings: Settings, stage: str) -> list[str]:
    """Stages an application may move to with a stage change (hiring has its own action)."""
    if stage in FINAL_STAGES:
        return []
    stages = open_stages(settings)
    later = stages[stages.index(stage) + 1:] if stage in stages else []
    return [*later, REJECTED]


def status_label(stage: str) -> str:
    return STATUS_LABELS.get(stage, stage.replace("_", " ").capitalize())


def recruitment_settings(settings: Settings) -> RecruitmentSettings:
    return RecruitmentSettings(stages=all_stages(settings), open_stages=open_stages(settings),
                               scorecard_criteria=settings.talent.scorecard_criteria,
                               max_cv_mb=settings.talent.max_cv_mb)


def _change_stage(db: Session, actor, application: Application, to_stage: str, note: str | None,
                  publish: bool = True) -> None:
    from_stage = application.stage
    application.stage = to_stage
    application.stage_changed_at = utcnow()
    repo.add(db, StageChange(application_id=application.id, from_stage=from_stage, to_stage=to_stage,
                             changed_by_id=actor.id if actor else None,
                             changed_by_name=actor.full_name if actor else None, note=note))
    if to_stage == REJECTED:
        for interview in repo.interviews_of(db, application.id):
            if interview.status == InterviewStatus.SCHEDULED:
                interview.status = InterviewStatus.CANCELLED
    if actor is not None:
        audit.record(db, "application.stage_changed", actor, "application", application.id,
                     f"{from_stage} → {to_stage}")
    if publish:
        bus.publish("application.stage_changed", db=db, actor=actor, application_id=application.id,
                    from_stage=from_stage, to_stage=to_stage, applicant_user_id=application.applicant_user_id,
                    posting_title=application.posting.title, status_label=status_label(to_stage))


# ---------- Requisitions (FR-TAL-01) ----------

def _requisition_out(db: Session, user, req: JobRequisition) -> RequisitionOut:
    manager = employees.get(db, req.hiring_manager_id) if req.hiring_manager_id else None
    return RequisitionOut(
        id=req.id, position_id=req.position_id, position_title=req.position_title,
        department_name=req.department_name, seats=req.seats, filled=req.filled, reason=req.reason,
        status=req.status, hiring_manager_id=req.hiring_manager_id,
        hiring_manager_name=manager.full_name if manager else None, requested_by_name=req.requested_by_name,
        decided_by_name=req.decided_by_name, decided_at=req.decided_at, decision_note=req.decision_note,
        created_at=req.created_at, posting_id=req.posting.id if req.posting else None,
        can_decide=(user.has_any_role(Role.HR) and req.status == RequisitionStatus.PENDING
                    and req.requested_by_id != user.id),
    )


def _get_requisition(db: Session, requisition_id: int) -> JobRequisition:
    req = repo.get_requisition(db, requisition_id)
    if req is None:
        raise NotFound("Requisition not found")
    return req


def _active_employee(db: Session, employee_id: int, label: str):
    employee = employees.get(db, employee_id)
    if not employee.is_active:
        raise ValidationFailed(f"The {label} is a former employee")
    return employee


def create_requisition(db: Session, user, data: RequisitionCreate) -> RequisitionOut:
    position = organization.position_out(db, organization.get_position(db, data.position_id))
    free = position.vacant - repo.open_seats_requested(db, position.id)
    if data.seats > free:
        raise Conflict(f"{position.title} has {max(free, 0)} free seat(s) that are not already requested")
    manager_id = data.hiring_manager_id
    if manager_id is None:
        me = employees.viewer_record(db, user)
        manager_id = me.id if me and me.is_active else None
    if manager_id is not None:
        _active_employee(db, manager_id, "hiring manager")

    req = repo.add(db, JobRequisition(
        position_id=position.id, position_title=position.title, department_name=position.department_name,
        seats=data.seats, reason=data.reason, hiring_manager_id=manager_id,
        requested_by_id=user.id, requested_by_name=user.full_name))
    audit.record(db, "requisition.submitted", user, "requisition", req.id, f"{position.title} × {data.seats}")
    bus.publish("requisition.submitted", db=db, actor=user, requisition_id=req.id, position_title=position.title,
                requested_by_name=user.full_name)
    db.commit()
    return _requisition_out(db, user, req)


def list_requisitions(db: Session, user, params: PageParams, status: str | None = None, mine: bool = False):
    """HR and recruiters see all requisitions; managers see the ones they opened."""
    own = mine or not user.has_any_role(*RECRUITING_ROLES)
    items, total = repo.search_requisitions(db, params, status, requested_by_id=user.id if own else None)
    return [_requisition_out(db, user, r) for r in items], total


def get_requisition(db: Session, user, requisition_id: int) -> RequisitionOut:
    req = _get_requisition(db, requisition_id)
    if not (user.has_any_role(*RECRUITING_ROLES) or req.requested_by_id == user.id):
        raise PermissionDenied("You can only see the requisitions you opened")
    return _requisition_out(db, user, req)


def decide_requisition(db: Session, user, requisition_id: int, approved: bool, note: str | None) -> RequisitionOut:
    req = _get_requisition(db, requisition_id)
    if req.status != RequisitionStatus.PENDING:
        raise Conflict("This requisition has already been decided")
    if req.requested_by_id == user.id:
        raise PermissionDenied("Another HR specialist must decide your own requisition")
    if not approved and not note:
        raise ValidationFailed("Tell the manager why the requisition is rejected")
    req.status = RequisitionStatus.APPROVED if approved else RequisitionStatus.REJECTED
    req.decided_by_name, req.decided_at, req.decision_note = user.full_name, utcnow(), note
    audit.record(db, f"requisition.{req.status}", user, "requisition", req.id, req.position_title)
    bus.publish("requisition.decided", db=db, actor=user, requisition_id=req.id, approved=approved,
                position_title=req.position_title, manager_user_id=req.requested_by_id, note=note)
    db.commit()
    return _requisition_out(db, user, req)


# ---------- Postings (FR-TAL-01, FR-TAL-02) ----------

def _requirements(db: Session, position_id: int, catalog=None) -> list[Requirement]:
    catalog = catalog or competencies.names(db)
    levels = competencies.required_levels(db, position_id)
    return sorted((Requirement(competency_id=cid, competency_name=catalog[cid].name, level=level)
                   for cid, level in levels.items()), key=lambda r: (-r.level, r.competency_name))


def _public_out(db: Session, posting: JobPosting, catalog=None) -> PublicPostingOut:
    return PublicPostingOut(
        id=posting.id, title=posting.title, department_name=posting.department_name,
        description=posting.description, location=posting.location, employment_type=posting.employment_type,
        closes_on=posting.closes_on, published_at=posting.created_at,
        requirements=_requirements(db, posting.position_id, catalog))


def _posting_out(db: Session, posting: JobPosting, counts: dict[str, int], catalog=None,
                 applied: bool = False) -> PostingOut:
    return PostingOut(
        **_public_out(db, posting, catalog).model_dump(), requisition_id=posting.requisition_id,
        position_id=posting.position_id, visibility=posting.visibility, status=posting.status,
        seats=posting.requisition.seats, filled=posting.requisition.filled, stage_counts=counts, applied=applied)


def _get_posting(db: Session, posting_id: int) -> JobPosting:
    posting = repo.get_posting(db, posting_id)
    if posting is None:
        raise NotFound("Posting not found")
    return posting


def _is_open(posting: JobPosting, visibilities) -> bool:
    return (posting.status == PostingStatus.PUBLISHED and posting.visibility in visibilities
            and (posting.closes_on is None or posting.closes_on >= date.today()))


def publish_posting(db: Session, user, requisition_id: int, data: PostingCreate) -> PostingOut:
    req = _get_requisition(db, requisition_id)
    if req.status != RequisitionStatus.APPROVED:
        raise Conflict("Only an approved requisition can be published")
    if req.posting is not None:
        raise Conflict("This requisition already has a posting")
    posting = repo.add(db, JobPosting(
        requisition_id=req.id, position_id=req.position_id, title=data.title or req.position_title,
        department_name=req.department_name, description=data.description, location=data.location,
        employment_type=data.employment_type, visibility=data.visibility, closes_on=data.closes_on))
    audit.record(db, "posting.published", user, "posting", posting.id, f"{posting.title} ({posting.visibility})")
    db.commit()
    db.refresh(req)
    return _posting_out(db, posting, {})


def update_posting(db: Session, user, posting_id: int, changes: dict) -> PostingOut:
    posting = _get_posting(db, posting_id)
    if posting.status != PostingStatus.PUBLISHED:
        raise Conflict("A closed posting cannot be changed")
    for field, value in changes.items():
        if value is not None or field in ("location", "closes_on"):
            setattr(posting, field, value)
    audit.record(db, "posting.updated", user, "posting", posting.id, posting.title)
    db.commit()
    return _posting_out(db, posting, repo.stage_counts(db, [posting.id]).get(posting.id, {}))


def close_posting(db: Session, user, posting_id: int) -> PostingOut:
    posting = _get_posting(db, posting_id)
    if posting.status == PostingStatus.CLOSED:
        raise Conflict("This posting is already closed")
    posting.status = PostingStatus.CLOSED
    audit.record(db, "posting.closed", user, "posting", posting.id, posting.title)
    db.commit()
    return _posting_out(db, posting, repo.stage_counts(db, [posting.id]).get(posting.id, {}))


def list_postings(db: Session, params: PageParams, status: str | None = None):
    items, total = repo.search_postings(db, params, status)
    counts = repo.stage_counts(db, [p.id for p in items])
    catalog = competencies.names(db)
    return [_posting_out(db, p, counts.get(p.id, {}), catalog) for p in items], total


def get_posting(db: Session, posting_id: int) -> PostingOut:
    posting = _get_posting(db, posting_id)
    return _posting_out(db, posting, repo.stage_counts(db, [posting.id]).get(posting.id, {}))


def public_postings(db: Session, query: str | None = None) -> list[PublicPostingOut]:
    """The careers page: published, not expired, external postings only (NFR-SEC-05)."""
    catalog = competencies.names(db)
    return [_public_out(db, p, catalog) for p in repo.open_postings(db, EXTERNAL, date.today(), query)]


def public_posting(db: Session, posting_id: int) -> PublicPostingOut:
    posting = repo.get_posting(db, posting_id)
    if posting is None or not _is_open(posting, EXTERNAL):
        raise NotFound("This job is not open")  # internal or closed postings look the same as missing ones
    return _public_out(db, posting)


def internal_postings(db: Session, user, query: str | None = None) -> list[PostingOut]:
    """The internal job board for employees (FR-TAL-16)."""
    catalog = competencies.names(db)
    applied = {a.posting_id for a in repo.applications_of_user(db, user.id)}
    postings = repo.open_postings(db, INTERNAL, date.today(), query)
    return [_posting_out(db, p, {}, catalog, applied=p.id in applied) for p in postings]


def open_internal_posting_for(db: Session, position_id: int) -> int | None:
    """An open internal posting for a position, used by career paths (FR-TAL-16)."""
    postings = [p for p in repo.open_postings(db, INTERNAL, date.today()) if p.position_id == position_id]
    return postings[0].id if postings else None


# ---------- Applying (FR-TAL-02, FR-TAL-03, FR-TAL-16) ----------

def _parse_skills(db: Session, raw: str | None) -> list[LevelItem]:
    try:
        items = LevelList(items=json.loads(raw or "[]")).items
    except (ValueError, TypeError, ValidationError):
        raise ValidationFailed('Skills must be a list like [{"competency_id": 1, "level": 3}] with levels 1–5') from None
    catalog = competencies.names(db)
    unknown = [i.competency_id for i in items if i.competency_id not in catalog]
    if unknown:
        raise ValidationFailed(f"Unknown competency id(s): {', '.join(map(str, unknown))}")
    return items


def _save_cv(settings: Settings, filename: str, content_type: str, content: bytes) -> str:
    if content_type not in CV_TYPES:
        raise ValidationFailed("Upload your CV as a PDF or Word file")
    if not content:
        raise ValidationFailed("The CV file is empty")
    if len(content) > settings.talent.max_cv_mb * 1024 * 1024:
        raise ValidationFailed(f"The CV file is larger than {settings.talent.max_cv_mb} MB")
    key = uuid.uuid4().hex + CV_TYPES[content_type]  # never the name the applicant chose
    folder = settings.uploads_path / "cv"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / key).write_bytes(content)
    return key


def _new_application(db: Session, user, posting: JobPosting, skills: list[LevelItem], **fields) -> Application:
    if repo.find_application(db, posting.id, user.id):
        raise Conflict("You have already applied to this job")
    levels = {i.competency_id: i.level for i in skills}
    application = repo.add(db, Application(
        posting_id=posting.id, applicant_user_id=user.id, skills=json.dumps([i.model_dump() for i in skills]),
        match_score=screening.score(levels, competencies.required_levels(db, posting.position_id)),
        stage=FIRST_STAGE, stage_changed_at=utcnow(), **fields))
    repo.add(db, StageChange(application_id=application.id, from_stage=None, to_stage=application.stage,
                             changed_by_id=user.id, changed_by_name=user.full_name))
    audit.record(db, "application.submitted", user, "application", application.id, posting.title)
    bus.publish("application.submitted", db=db, actor=user, application_id=application.id,
                posting_title=posting.title, applicant_name=application.full_name, internal=application.internal)
    return application


def apply_external(db: Session, settings: Settings, user, posting_id: int, phone: str | None,
                   cover_letter: str | None, skills: str | None, cv: tuple[str, str, bytes] | None) -> MyApplication:
    posting = repo.get_posting(db, posting_id)
    if posting is None or not _is_open(posting, EXTERNAL):
        raise NotFound("This job is not open")
    if cv is None:
        raise ValidationFailed("Attach your CV")
    items = _parse_skills(db, skills)
    if repo.find_application(db, posting.id, user.id):
        raise Conflict("You have already applied to this job")
    filename, content_type, content = cv
    key = _save_cv(settings, filename, content_type, content)
    application = _new_application(
        db, user, posting, items, full_name=user.full_name, email=user.email, phone=phone,
        cover_letter=cover_letter, cv_storage_key=key, cv_filename=filename[:255], cv_content_type=content_type)
    db.commit()
    return _my_out(db, application)


def apply_internal(db: Session, user, posting_id: int, cover_letter: str | None) -> MyApplication:
    """Employees apply with their assessed competency levels (FR-TAL-16, AD-11)."""
    me = employees.get_own(db, user)
    if not me.is_active:
        raise PermissionDenied("Former employees cannot apply internally")
    posting = repo.get_posting(db, posting_id)
    if posting is None or not _is_open(posting, INTERNAL):
        raise NotFound("This job is not open for internal applications")
    if me.position_id == posting.position_id:
        raise Conflict("You already work in this position")
    levels = competencies.employee_levels(db, me.id)
    items = [LevelItem(competency_id=cid, level=level) for cid, level in levels.items()]
    application = _new_application(db, user, posting, items, full_name=me.full_name, email=me.email,
                                   phone=me.phone, cover_letter=cover_letter, employee_id=me.id)
    db.commit()
    return _my_out(db, application)


def _my_out(db: Session, application: Application) -> MyApplication:
    now = utcnow()
    upcoming = [i.scheduled_at for i in repo.interviews_of(db, application.id)
                if i.status == InterviewStatus.SCHEDULED and i.scheduled_at >= now]
    return MyApplication(
        id=application.id, posting_id=application.posting_id, posting_title=application.posting.title,
        department_name=application.posting.department_name, status=application.stage,
        status_label=status_label(application.stage), created_at=application.created_at,
        updated_at=application.stage_changed_at or application.created_at,
        upcoming_interview=min(upcoming) if upcoming else None)


def my_applications(db: Session, user) -> list[MyApplication]:
    """Applicants see only their own applications (NFR-PRV-05)."""
    return [_my_out(db, a) for a in repo.applications_of_user(db, user.id)]


# ---------- Reviewing applications (FR-TAL-03, FR-TAL-04) ----------

def _summary(application: Application) -> ApplicationSummary:
    return ApplicationSummary(
        id=application.id, posting_id=application.posting_id, posting_title=application.posting.title,
        full_name=application.full_name, internal=application.internal, match_score=application.match_score,
        stage=application.stage, created_at=application.created_at, stage_changed_at=application.stage_changed_at)


def list_applications(db: Session, params: PageParams, posting_id: int | None = None, stage: str | None = None,
                      min_score: float | None = None, query: str | None = None, sort: str = "score"):
    items, total = repo.search_applications(db, params, posting_id, stage, min_score, query, sort)
    return [_summary(a) for a in items], total


def _get_application(db: Session, application_id: int) -> Application:
    application = repo.get_application(db, application_id)
    if application is None:
        raise NotFound("Application not found")
    return application


def _skills_of(application: Application) -> list[LevelItem]:
    return [LevelItem(**item) for item in json.loads(application.skills or "[]")]


def _can_hire(settings: Settings, application: Application) -> bool:
    req = application.posting.requisition
    return (application.stage == open_stages(settings)[-1] and req.status == RequisitionStatus.APPROVED
            and req.filled < req.seats)


def application_detail(db: Session, settings: Settings, application_id: int) -> ApplicationDetail:
    application = _get_application(db, application_id)
    skills = _skills_of(application)
    catalog = competencies.names(db)
    required = competencies.required_levels(db, application.posting.position_id)
    match = competencies.gaps(required, {i.competency_id: i.level for i in skills}, catalog)
    req = application.posting.requisition
    manager = employees.get(db, req.hiring_manager_id) if req.hiring_manager_id else None
    return ApplicationDetail(
        **_summary(application).model_dump(), requisition_id=req.id,
        hiring_manager_name=manager.full_name if manager else None, email=application.email, phone=application.phone,
        cover_letter=application.cover_letter, has_cv=application.cv_storage_key is not None,
        employee_id=application.employee_id, skills=skills,
        skill_match=[SkillMatch(**g.model_dump()) for g in match],
        history=[StageChangeOut(from_stage=c.from_stage, to_stage=c.to_stage, changed_by_name=c.changed_by_name,
                                note=c.note, created_at=c.created_at)
                 for c in repo.stage_history(db, application.id)],
        interviews=[_interview_out(i) for i in repo.interviews_of(db, application.id)],
        next_stages=next_stages(settings, application.stage), can_hire=_can_hire(settings, application),
        anonymized=application.anonymized_at is not None)


def cv_file(db: Session, settings: Settings, user, application_id: int):
    """The CV and its path; every download is audited (NFR-PRV-02)."""
    application = _get_application(db, application_id)
    if application.cv_storage_key is None:
        raise NotFound("This application has no CV")
    path = settings.uploads_path / "cv" / application.cv_storage_key
    if not path.is_file():
        raise NotFound("The CV file is missing")
    audit.record(db, "application.cv_downloaded", user, "application", application.id, application.full_name)
    db.commit()
    return application, path


def move_stage(db: Session, settings: Settings, user, application_id: int, to_stage: str,
               note: str | None) -> ApplicationDetail:
    application = _get_application(db, application_id)
    if to_stage == HIRED:
        raise ValidationFailed("Use the hire action to hire an applicant")
    if to_stage not in all_stages(settings):
        raise ValidationFailed(f'Unknown stage "{to_stage}"')
    if to_stage not in next_stages(settings, application.stage):
        raise Conflict(f"An application cannot move from {application.stage} to {to_stage}")
    _change_stage(db, user, application, to_stage, note)
    db.commit()
    return application_detail(db, settings, application.id)


# ---------- Interviews (FR-TAL-05) ----------

def _interview_out(interview: Interview, only_for: int | None = None) -> InterviewOut:
    cards = [c for c in interview.scorecards if only_for is None or c.interviewer_id == only_for]
    ratings = [v for c in interview.scorecards if c.ratings for v in json.loads(c.ratings).values()]
    return InterviewOut(
        id=interview.id, application_id=interview.application_id, applicant_name=interview.application.full_name,
        posting_title=interview.application.posting.title, scheduled_at=interview.scheduled_at,
        duration_minutes=interview.duration_minutes, location=interview.location, status=interview.status,
        scorecards=[ScorecardOut(interviewer_id=c.interviewer_id, interviewer_name=c.interviewer_name,
                                 ratings=json.loads(c.ratings) if c.ratings else None,
                                 recommendation=c.recommendation, comment=c.comment, submitted_at=c.submitted_at)
                    for c in cards],
        average_rating=round(sum(ratings) / len(ratings), 2) if ratings and only_for is None else None)


def schedule_interview(db: Session, settings: Settings, user, application_id: int,
                       data: InterviewCreate) -> InterviewOut:
    application = _get_application(db, application_id)
    if application.stage in FINAL_STAGES:
        raise Conflict("Interviews can only be scheduled for open applications")
    if data.scheduled_at.tzinfo is None:
        raise ValidationFailed("Give the interview time with its time zone")
    if data.scheduled_at < utcnow():
        raise ValidationFailed("The interview time is in the past")
    interviewers = []
    for user_id in dict.fromkeys(data.interviewer_ids):
        interviewer = users.get(db, user_id)
        if not interviewer.is_active or not interviewer.has_any_role(*INTERNAL_ROLES):
            raise ValidationFailed(f"{interviewer.full_name} cannot be an interviewer")
        if interviewer.id == application.applicant_user_id:
            raise ValidationFailed("The applicant cannot interview themselves")
        interviewers.append(interviewer)

    interview = repo.add(db, Interview(application_id=application.id, scheduled_at=data.scheduled_at,
                                       duration_minutes=data.duration_minutes, location=data.location))
    for interviewer in interviewers:
        repo.add(db, Scorecard(interview_id=interview.id, interviewer_id=interviewer.id,
                               interviewer_name=interviewer.full_name))
    db.refresh(interview)
    audit.record(db, "interview.scheduled", user, "application", application.id,
                 f"{data.scheduled_at:%Y-%m-%d %H:%M} with {len(interviewers)} interviewer(s)")
    bus.publish("interview.scheduled", db=db, actor=user, interview_id=interview.id,
                scheduled_at=data.scheduled_at, interviewer_user_ids=[i.id for i in interviewers],
                applicant_user_id=application.applicant_user_id, applicant_name=application.full_name,
                posting_title=application.posting.title)
    db.commit()
    return _interview_out(interview)


def interviewer_options(db: Session, query: str | None) -> list[Interviewer]:
    """Active staff whose name or email matches, for the interview panel picker."""
    found, _ = users.search(db, PageParams(page=1, size=40), query)
    return [Interviewer(id=u.id, full_name=u.full_name, email=u.email) for u in found
            if u.is_active and u.has_any_role(*INTERNAL_ROLES)][:20]


def cancel_interview(db: Session, user, interview_id: int) -> InterviewOut:
    interview = repo.get_interview(db, interview_id)
    if interview is None:
        raise NotFound("Interview not found")
    if interview.status != InterviewStatus.SCHEDULED:
        raise Conflict("Only a scheduled interview can be cancelled")
    interview.status = InterviewStatus.CANCELLED
    audit.record(db, "interview.cancelled", user, "application", interview.application_id)
    db.commit()
    return _interview_out(interview)


def my_scorecards(db: Session, user) -> list[MyScorecard]:
    """Interviews of the signed-in interviewer. Each one sees only their own scorecard,
    so evaluations stay independent."""
    return [MyScorecard(interview=_interview_out(c.interview, only_for=user.id), submitted=c.submitted_at is not None)
            for c in repo.scorecards_of_interviewer(db, user.id)
            if c.interview.status != InterviewStatus.CANCELLED]


def submit_scorecard(db: Session, settings: Settings, user, interview_id: int, data: ScorecardSubmit) -> MyScorecard:
    interview = repo.get_interview(db, interview_id)
    card = next((c for c in interview.scorecards if c.interviewer_id == user.id), None) if interview else None
    if card is None:
        raise NotFound("You are not an interviewer of this interview")
    if interview.status == InterviewStatus.CANCELLED:
        raise Conflict("This interview was cancelled")
    if card.submitted_at is not None:
        raise Conflict("You have already submitted your scorecard")
    criteria = settings.talent.scorecard_criteria
    missing = [c for c in criteria if c not in data.ratings]
    unknown = [c for c in data.ratings if c not in criteria]
    if missing or unknown:
        raise ValidationFailed(f"Rate exactly these criteria: {', '.join(criteria)}")
    card.ratings = json.dumps({c: data.ratings[c] for c in criteria})
    card.recommendation, card.comment, card.submitted_at = data.recommendation, data.comment, utcnow()
    if all(c.submitted_at for c in interview.scorecards):
        interview.status = InterviewStatus.COMPLETED
    audit.record(db, "interview.scorecard_submitted", user, "application", interview.application_id,
                 f"recommendation: {data.recommendation}")
    db.commit()
    return MyScorecard(interview=_interview_out(interview, only_for=user.id), submitted=True)


# ---------- Hiring (FR-TAL-06, FR-TAL-16, AD-9) ----------

def _split_name(full_name: str) -> tuple[str, str]:
    parts = full_name.strip().rsplit(" ", 1)
    return (parts[0], parts[1]) if len(parts) == 2 else (parts[0], parts[0])


def hire(db: Session, settings: Settings, user, application_id: int, data: HireRequest) -> HireResult:
    """Hire an applicant in one transaction (NFR-REL-03).

    The application and the requisition are changed first, in this session; then the Core HR
    service creates (or moves) the employee and commits. ``employee.hired`` is published inside
    that call, so the onboarding checklist is part of the same commit. If anything fails before
    the commit, the session is closed without committing and nothing is saved.
    """
    application = _get_application(db, application_id)
    last = open_stages(settings)[-1]
    if application.stage != last:
        raise Conflict(f"Only applications at the {last} stage can be hired")
    req = application.posting.requisition
    if req.status != RequisitionStatus.APPROVED or req.filled >= req.seats:
        raise Conflict("The requisition of this job has no open seat")
    manager_id = data.manager_id or req.hiring_manager_id

    _change_stage(db, user, application, HIRED, f"Start date {data.start_date}", publish=False)
    req.filled += 1
    if req.filled >= req.seats:
        req.status = RequisitionStatus.CLOSED
        application.posting.status = PostingStatus.CLOSED
    db.flush()

    password = None
    if application.internal:
        changes = {"position_id": req.position_id, "change_date": data.start_date}
        if manager_id and manager_id != application.employee_id:
            changes["manager_id"] = manager_id
        employee = employees.update_employee(db, user, application.employee_id, changes)  # commits
    else:
        first, last_name = _split_name(application.full_name)
        try:
            new = EmployeeCreate(first_name=first, last_name=last_name, email=data.work_email or application.email,
                                 phone=application.phone, position_id=req.position_id, manager_id=manager_id,
                                 hire_date=data.start_date)
        except ValidationError as error:
            raise ValidationFailed(error.errors()[0]["msg"]) from None
        employee, password = employees.create_employee(db, settings, user, new)  # commits

    bus.publish("candidate.hired", db=db, actor=user, application_id=application.id, employee_id=employee.id,
                internal=application.internal, applicant_user_id=application.applicant_user_id,
                posting_title=application.posting.title)
    db.commit()
    return HireResult(application_id=application.id, employee_id=employee.id, employee_no=employee.employee_no,
                      internal=application.internal, temporary_password=password)


# ---------- Retention (NFR-PRV-07) ----------

def anonymize_expired(db: Session, settings: Settings, actor=None, now: datetime | None = None) -> int:
    """Remove personal data of applications rejected longer than the retention period ago."""
    moment = (now or utcnow()) - timedelta(days=30 * settings.talent.candidate_retention_months)
    expired = repo.rejected_before(db, moment)
    for application in expired:
        if application.cv_storage_key:
            (settings.uploads_path / "cv" / application.cv_storage_key).unlink(missing_ok=True)
        application.full_name = "Anonymized applicant"
        application.email = f"anonymized-{application.id}@invalid"
        application.phone = application.cover_letter = None
        application.cv_storage_key = application.cv_filename = application.cv_content_type = None
        application.anonymized_at = utcnow()
    if expired:
        audit.record(db, "application.anonymized", actor, "application", None,
                     f"{len(expired)} rejected application(s) older than "
                     f"{settings.talent.candidate_retention_months} months")
    db.commit()
    return len(expired)


# ---------- For other modules ----------

def recruitment_stats(db: Session, start: datetime, end: datetime) -> list[dict]:
    """Per posting: applications received in the period, hires and average days to hire (Module 3)."""
    stats: dict[int, dict] = {}
    for a in repo.applications_in(db, start, end):
        row = stats.setdefault(a.posting_id, {"posting_id": a.posting_id, "posting_title": a.posting.title,
                                              "applications": 0, "hires": 0, "days_to_hire": [], "stages": {}})
        row["applications"] += 1
        row["stages"][a.stage] = row["stages"].get(a.stage, 0) + 1
        if a.stage == HIRED and a.stage_changed_at:
            row["hires"] += 1
            row["days_to_hire"].append((a.stage_changed_at - a.created_at).days)
    for row in stats.values():
        days = row.pop("days_to_hire")
        row["average_days_to_hire"] = round(sum(days) / len(days), 1) if days else None
    return list(stats.values())


def application_facts(db: Session, settings: Settings, start: datetime, end: datetime) -> list[ApplicationFact]:
    """Applications received in the period (and older ones hired in it), with the furthest stage each
    reached, from the recorded stage changes (Module 3: funnel, time to hire, internal hires)."""
    order = [*open_stages(settings), HIRED]
    furthest: dict[int, int] = {}
    for application_id, stage in repo.stage_changes_of_applications(db, start, end):
        if stage in order:
            furthest[application_id] = max(furthest.get(application_id, 0), order.index(stage))
    return [ApplicationFact(
        application_id=a.id, requisition_id=a.posting.requisition_id, position_id=a.posting.position_id,
        internal=a.internal, applied_at=a.created_at,
        stage=a.stage, furthest_stage=order[furthest.get(a.id, 0)],
        hired_at=a.stage_changed_at if a.stage == HIRED else None, match_score=a.match_score,
    ) for a in repo.applications_for_analytics(db, start, end)]


def requisition_facts(db: Session) -> list[RequisitionFact]:
    """Every requisition with its seats and dates (Module 3: open requisitions, time to fill)."""
    return [RequisitionFact(requisition_id=r.id, position_id=r.position_id, status=r.status, seats=r.seats,
                            filled=r.filled, created_at=r.created_at, decided_at=r.decided_at)
            for r in repo.all_requisitions(db)]


def register_screener(screener) -> None:
    """Replace the rule-based match score, e.g. with an AI screener from Module 4 (AD-13)."""
    screening.set_screener(screener)
