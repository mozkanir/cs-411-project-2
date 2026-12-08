from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, delete, false, func, or_, select, true, update
from sqlalchemy.orm import Session

from app.ai.decisions.models import ContextType, Recommendation, RecommendationOption, RecommendationStatus
from app.pagination import PageParams


@dataclass(frozen=True)
class Viewer:
    """What decides which memos a user may see."""

    user_id: int
    employee_id: int | None
    hr: bool
    recruiter: bool
    reports: frozenset[int] | None  # direct reports today; None: not a manager


def _visible(v: Viewer):
    """HR: all. Recruiters: recruitment. Managers: what they asked for and the development of their reports, as long
    as everyone in the memo reports to them. Nobody sees a memo in which they appear themselves."""
    r, o = Recommendation, RecommendationOption
    allowed = [true() if v.hr else false()]
    if v.recruiter:
        allowed.append(r.context == ContextType.RECRUITMENT)
    if v.reports is not None:
        somebody_else = select(o.id).where(o.recommendation_id == r.id, o.employee_id.is_not(None),
                                           o.employee_id.not_in(v.reports)).exists()
        allowed.append(and_(r.context != ContextType.RECRUITMENT,
                            or_(r.created_by_id == v.user_id, r.context == ContextType.DEVELOPMENT),
                            or_(r.employee_id.is_(None), r.employee_id.in_(v.reports)), ~somebody_else))
    condition = or_(*allowed)
    if v.employee_id is not None:
        myself = select(o.id).where(o.recommendation_id == r.id, o.employee_id == v.employee_id).exists()
        condition = and_(condition, or_(r.employee_id.is_(None), r.employee_id != v.employee_id), ~myself)
    return condition


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def get(db: Session, viewer: Viewer, recommendation_id: int) -> Recommendation | None:
    return db.scalar(select(Recommendation).where(Recommendation.id == recommendation_id, _visible(viewer))
                     .execution_options(populate_existing=True))


def search(db: Session, viewer: Viewer, params: PageParams, context: str | None, status: str | None):
    stmt = select(Recommendation).where(_visible(viewer))
    if context:
        stmt = stmt.where(Recommendation.context == context)
    if status:
        stmt = stmt.where(Recommendation.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    return list(db.scalars(stmt.order_by(Recommendation.id.desc()).offset(params.offset).limit(params.size))), total


def decide(db: Session, recommendation_id: int, **values) -> bool:
    """Save a decision if there is none yet: of two people who decide at the same time, one succeeds."""
    result = db.execute(update(Recommendation).where(
        Recommendation.id == recommendation_id, Recommendation.status == RecommendationStatus.PENDING,
    ).values(**values).execution_options(synchronize_session=False))
    return result.rowcount == 1


def _delete(db: Session, ids: list[int]) -> int:
    db.execute(delete(RecommendationOption).where(RecommendationOption.recommendation_id.in_(ids))
               .execution_options(synchronize_session=False))
    db.execute(delete(Recommendation).where(Recommendation.id.in_(ids)).execution_options(synchronize_session=False))
    return len(ids)


def delete_pending(db: Session, user_id: int, context: str, subject_id: int | None) -> int:
    return _delete(db, list(db.scalars(select(Recommendation.id).where(
        Recommendation.created_by_id == user_id, Recommendation.context == context,
        Recommendation.status == RecommendationStatus.PENDING,
        Recommendation.subject_id.is_(None) if subject_id is None else Recommendation.subject_id == subject_id))))


def delete_before(db: Session, moment: datetime) -> int:
    return _delete(db, list(db.scalars(select(Recommendation.id).where(Recommendation.created_at < moment))))


def facts_since(db: Session, moment: datetime):
    """(context, status, offline, created, decided) without people or content, for the oversight report."""
    r = Recommendation
    return db.execute(select(r.context, r.status, r.offline, r.created_at, r.decided_at)
                      .where(r.created_at >= moment)).all()
