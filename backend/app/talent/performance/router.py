"""Performance & goal management API (FR-TAL-09…12)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.performance import service
from app.talent.performance.schemas import (
    Appraisal,
    Colleague,
    CycleCreate,
    CycleOut,
    FeedbackAnswer,
    FeedbackRequestCreate,
    FeedbackResults,
    FeedbackTask,
    GoalCreate,
    GoalOut,
    GoalUpdate,
    KeyResultUpdate,
    NoteCreate,
    NoteOut,
    ReviewOut,
)

router = APIRouter(tags=["performance"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


@router.get("/api/review-cycles", response_model=list[CycleOut])
def list_cycles(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.list_cycles(db)


@router.post("/api/review-cycles", response_model=CycleOut, status_code=201)
def open_cycle(body: CycleCreate, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.open_cycle(db, user, body)


@router.post("/api/review-cycles/{cycle_id}/close", response_model=CycleOut)
def close_cycle(cycle_id: int, db: Session = Depends(get_db), user=Depends(hr_only)):
    return service.close_cycle(db, user, cycle_id)


@router.get("/api/goals", response_model=list[GoalOut])
def list_goals(cycle_id: int, employee_id: int | None = None, db: Session = Depends(get_db), user=Depends(staff)):
    return service.list_goals(db, user, cycle_id, employee_id)


@router.post("/api/goals", response_model=GoalOut, status_code=201)
def create_goal(body: GoalCreate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.create_goal(db, user, body)


@router.patch("/api/goals/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: int, body: GoalUpdate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.update_goal(db, user, goal_id, body.model_dump(exclude_unset=True))


@router.delete("/api/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    service.delete_goal(db, user, goal_id)


@router.patch("/api/key-results/{kr_id}", response_model=GoalOut)
def update_key_result(kr_id: int, body: KeyResultUpdate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.update_key_result(db, user, kr_id, body.current)


@router.get("/api/reviews", response_model=list[ReviewOut])
def list_reviews(cycle_id: int, scope: str = Query("mine", pattern="^(mine|team|all)$"),
                 db: Session = Depends(get_db), user=Depends(staff)):
    return service.list_reviews(db, user, cycle_id, scope)


@router.get("/api/reviews/{review_id}", response_model=ReviewOut)
def get_review(review_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.get_review(db, user, review_id)


@router.post("/api/reviews/{review_id}/self", response_model=ReviewOut)
def self_assess(review_id: int, body: Appraisal, db: Session = Depends(get_db), user=Depends(staff)):
    return service.self_assess(db, user, review_id, body.rating, body.comment)


@router.post("/api/reviews/{review_id}/manager", response_model=ReviewOut)
def manager_assess(review_id: int, body: Appraisal, db: Session = Depends(get_db), user=Depends(staff)):
    return service.manager_assess(db, user, review_id, body.rating, body.comment)


@router.post("/api/reviews/{review_id}/feedback-requests", response_model=ReviewOut)
def request_feedback(review_id: int, body: FeedbackRequestCreate, db: Session = Depends(get_db),
                     user=Depends(staff)):
    return service.request_feedback(db, user, review_id, body.reviewer_ids)


@router.get("/api/reviews/{review_id}/feedback", response_model=FeedbackResults)
def feedback_results(review_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                     user=Depends(staff)):
    return service.feedback_results(db, settings, user, review_id)


@router.get("/api/feedback-requests/mine", response_model=list[FeedbackTask])
def my_feedback_tasks(db: Session = Depends(get_db), user=Depends(staff)):
    return service.my_feedback_tasks(db, user)


@router.post("/api/feedback-requests/{request_id}/answer", status_code=204)
def answer_feedback(request_id: int, body: FeedbackAnswer, db: Session = Depends(get_db), user=Depends(staff)):
    service.answer_feedback(db, user, request_id, body.rating, body.strengths, body.improvements)


@router.post("/api/feedback-requests/{request_id}/decline", status_code=204)
def decline_feedback(request_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    service.decline_feedback(db, user, request_id)


@router.get("/api/feedback-notes", response_model=list[NoteOut])
def list_notes(employee_id: int | None = None, given: bool = False, db: Session = Depends(get_db),
               user=Depends(staff)):
    return service.list_notes(db, user, employee_id, given)


@router.post("/api/feedback-notes", response_model=NoteOut, status_code=201)
def give_note(body: NoteCreate, db: Session = Depends(get_db), user=Depends(staff)):
    return service.give_note(db, user, body)


@router.get("/api/performance/colleagues", response_model=list[Colleague])
def colleagues(q: str | None = Query(None, max_length=100), db: Session = Depends(get_db), _user=Depends(staff)):
    return service.colleagues(db, q)
