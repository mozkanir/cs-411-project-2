from datetime import date, datetime

from sqlalchemy import func, nulls_last, or_, select
from sqlalchemy.orm import Session

from app.database import fold
from app.pagination import PageParams
from app.talent.recruitment.models import (
    HIRED,
    REJECTED,
    Application,
    Interview,
    JobPosting,
    JobRequisition,
    PostingStatus,
    RequisitionStatus,
    Scorecard,
    StageChange,
    Visibility,
)


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def _page(db: Session, stmt, order, params: PageParams):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    items = db.scalars(stmt.order_by(*order).offset(params.offset).limit(params.size)).all()
    return list(items), total


# ---------- Requisitions ----------

def get_requisition(db: Session, requisition_id: int) -> JobRequisition | None:
    return db.get(JobRequisition, requisition_id)


def search_requisitions(db: Session, params: PageParams, status: str | None = None,
                        requested_by_id: int | None = None):
    stmt = select(JobRequisition)
    if status:
        stmt = stmt.where(JobRequisition.status == status)
    if requested_by_id:
        stmt = stmt.where(JobRequisition.requested_by_id == requested_by_id)
    return _page(db, stmt, (JobRequisition.created_at.desc(), JobRequisition.id.desc()), params)


def open_seats_requested(db: Session, position_id: int, exclude_id: int | None = None) -> int:
    """Seats of pending and approved requisitions for a position that are not filled yet."""
    stmt = select(func.coalesce(func.sum(JobRequisition.seats - JobRequisition.filled), 0)).where(
        JobRequisition.position_id == position_id,
        JobRequisition.status.in_((RequisitionStatus.PENDING, RequisitionStatus.APPROVED)))
    if exclude_id:
        stmt = stmt.where(JobRequisition.id != exclude_id)
    return db.scalar(stmt)


# ---------- Postings ----------

def get_posting(db: Session, posting_id: int) -> JobPosting | None:
    return db.get(JobPosting, posting_id)


def _open_postings(visibilities, today: date):
    return (select(JobPosting)
            .where(JobPosting.status == PostingStatus.PUBLISHED, JobPosting.visibility.in_(visibilities),
                   or_(JobPosting.closes_on.is_(None), JobPosting.closes_on >= today)))


def open_postings(db: Session, visibilities, today: date, query: str | None = None) -> list[JobPosting]:
    stmt = _open_postings(visibilities, today)
    if query:
        pattern = f"%{fold(query)}%"
        stmt = stmt.where(or_(func.fold(JobPosting.title).like(pattern),
                              func.fold(JobPosting.department_name).like(pattern)))
    return list(db.scalars(stmt.order_by(JobPosting.created_at.desc(), JobPosting.id.desc())))


def search_postings(db: Session, params: PageParams, status: str | None = None):
    stmt = select(JobPosting)
    if status:
        stmt = stmt.where(JobPosting.status == status)
    return _page(db, stmt, (JobPosting.created_at.desc(), JobPosting.id.desc()), params)


def stage_counts(db: Session, posting_ids: list[int]) -> dict[int, dict[str, int]]:
    rows = db.execute(select(Application.posting_id, Application.stage, func.count())
                      .where(Application.posting_id.in_(posting_ids))
                      .group_by(Application.posting_id, Application.stage))
    result: dict[int, dict[str, int]] = {}
    for posting_id, stage, count in rows:
        result.setdefault(posting_id, {})[stage] = count
    return result


# ---------- Applications ----------

def get_application(db: Session, application_id: int) -> Application | None:
    return db.get(Application, application_id)


def find_application(db: Session, posting_id: int, user_id: int) -> Application | None:
    return db.scalar(select(Application).where(Application.posting_id == posting_id,
                                               Application.applicant_user_id == user_id))


def applications_of_user(db: Session, user_id: int) -> list[Application]:
    return list(db.scalars(select(Application).where(Application.applicant_user_id == user_id)
                           .order_by(Application.created_at.desc())))


SORTS = {
    "score": (nulls_last(Application.match_score.desc()), Application.id),
    "newest": (Application.created_at.desc(), Application.id.desc()),
    "name": (func.fold(Application.full_name), Application.id),
}


def search_applications(db: Session, params: PageParams, posting_id: int | None = None,
                        stage: str | None = None, min_score: float | None = None,
                        query: str | None = None, sort: str = "score"):
    stmt = select(Application)
    if posting_id:
        stmt = stmt.where(Application.posting_id == posting_id)
    if stage == "active":
        stmt = stmt.where(Application.stage.not_in(("hired", REJECTED)))
    elif stage:
        stmt = stmt.where(Application.stage == stage)
    if min_score is not None:
        stmt = stmt.where(Application.match_score >= min_score)
    if query:
        stmt = stmt.where(func.fold(Application.full_name).like(f"%{fold(query)}%"))
    return _page(db, stmt, SORTS[sort], params)


def stage_history(db: Session, application_id: int) -> list[StageChange]:
    return list(db.scalars(select(StageChange).where(StageChange.application_id == application_id)
                           .order_by(StageChange.created_at, StageChange.id)))


def rejected_before(db: Session, moment: datetime) -> list[Application]:
    return list(db.scalars(select(Application).where(
        Application.stage == REJECTED, Application.anonymized_at.is_(None),
        Application.stage_changed_at < moment)))


def applications_in(db: Session, start: datetime, end: datetime) -> list[Application]:
    return list(db.scalars(select(Application).where(Application.created_at >= start,
                                                     Application.created_at < end)))


def applications_for_analytics(db: Session, start: datetime, end: datetime) -> list[Application]:
    """Applications received in the period, and older ones hired in it."""
    return list(db.scalars(select(Application).where(Application.created_at < end, or_(
        Application.created_at >= start,
        (Application.stage == HIRED) & (Application.stage_changed_at >= start)))))


def stage_changes_of_applications(db: Session, start: datetime, end: datetime) -> list[tuple[int, str]]:
    """``(application_id, to_stage)`` of the applications returned by ``applications_for_analytics``."""
    ids = select(Application.id).where(Application.created_at < end, or_(
        Application.created_at >= start, (Application.stage == HIRED) & (Application.stage_changed_at >= start)))
    return list(db.execute(select(StageChange.application_id, StageChange.to_stage)
                           .where(StageChange.application_id.in_(ids))).all())


def all_requisitions(db: Session) -> list[JobRequisition]:
    return list(db.scalars(select(JobRequisition).order_by(JobRequisition.id)))


# ---------- Interviews ----------

def get_interview(db: Session, interview_id: int) -> Interview | None:
    return db.get(Interview, interview_id)


def interviews_of(db: Session, application_id: int) -> list[Interview]:
    return list(db.scalars(select(Interview).where(Interview.application_id == application_id)
                           .order_by(Interview.scheduled_at)))


def scorecards_of_interviewer(db: Session, user_id: int) -> list[Scorecard]:
    return list(db.scalars(select(Scorecard).join(Interview)
                           .where(Scorecard.interviewer_id == user_id)
                           .order_by(Interview.scheduled_at.desc())))
