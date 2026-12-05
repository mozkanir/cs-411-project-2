from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.talent.performance.models import (
    CycleStatus,
    FeedbackNote,
    FeedbackRequest,
    FeedbackStatus,
    Goal,
    KeyResult,
    Review,
    ReviewCycle,
    ReviewStatus,
)


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def cycles(db: Session) -> list[ReviewCycle]:
    return list(db.scalars(select(ReviewCycle).order_by(ReviewCycle.start_date.desc(), ReviewCycle.id.desc())))


def get_cycle(db: Session, cycle_id: int) -> ReviewCycle | None:
    return db.get(ReviewCycle, cycle_id)


def find_cycle(db: Session, name: str) -> ReviewCycle | None:
    return db.scalar(select(ReviewCycle).where(func.lower(ReviewCycle.name) == name.lower()))


def goals(db: Session, cycle_id: int, employee_id: int | None = None) -> list[Goal]:
    stmt = select(Goal).where(Goal.cycle_id == cycle_id)
    if employee_id is not None:
        stmt = stmt.where(Goal.employee_id == employee_id)
    return list(db.scalars(stmt.order_by(Goal.id)))


def get_goal(db: Session, goal_id: int) -> Goal | None:
    return db.get(Goal, goal_id)


def get_key_result(db: Session, kr_id: int) -> KeyResult | None:
    return db.get(KeyResult, kr_id)


def reviews(db: Session, cycle_id: int, employee_ids: list[int] | None = None) -> list[Review]:
    stmt = select(Review).where(Review.cycle_id == cycle_id)
    if employee_ids is not None:
        stmt = stmt.where(Review.employee_id.in_(employee_ids))
    return list(db.scalars(stmt.order_by(Review.id)))


def get_review(db: Session, review_id: int) -> Review | None:
    return db.get(Review, review_id)


def find_review(db: Session, cycle_id: int, employee_id: int) -> Review | None:
    return db.scalar(select(Review).where(Review.cycle_id == cycle_id, Review.employee_id == employee_id))


def existing_review_employees(db: Session, cycle_id: int) -> set[int]:
    return set(db.scalars(select(Review.employee_id).where(Review.cycle_id == cycle_id)))


def completed_reviews(db: Session) -> list[Review]:
    """Completed reviews, newest cycle first."""
    return list(db.scalars(select(Review).join(ReviewCycle).where(Review.status == ReviewStatus.COMPLETED)
                           .order_by(ReviewCycle.end_date.desc(), Review.id.desc())))


def feedback_for_review(db: Session, review_id: int) -> list[FeedbackRequest]:
    return list(db.scalars(select(FeedbackRequest).where(FeedbackRequest.review_id == review_id)))


def feedback_of_reviewer(db: Session, user_id: int, status: str | None = FeedbackStatus.PENDING) -> list[FeedbackRequest]:
    stmt = select(FeedbackRequest).join(Review).join(ReviewCycle).where(FeedbackRequest.reviewer_id == user_id,
                                                                        ReviewCycle.status == CycleStatus.OPEN)
    if status:
        stmt = stmt.where(FeedbackRequest.status == status)
    return list(db.scalars(stmt.order_by(FeedbackRequest.id.desc())))


def get_feedback_request(db: Session, request_id: int) -> FeedbackRequest | None:
    return db.get(FeedbackRequest, request_id)


def notes_for(db: Session, employee_ids: list[int] | None, from_user_id: int | None = None,
              limit: int = 100) -> list[FeedbackNote]:
    stmt = select(FeedbackNote)
    if employee_ids is not None:
        stmt = stmt.where(FeedbackNote.to_employee_id.in_(employee_ids))
    if from_user_id is not None:
        stmt = stmt.where(FeedbackNote.from_user_id == from_user_id)
    return list(db.scalars(stmt.order_by(FeedbackNote.created_at.desc(), FeedbackNote.id.desc()).limit(limit)))
