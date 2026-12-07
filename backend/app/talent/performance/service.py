"""Performance & goal management (FR-TAL-09…12).

- HR opens a review cycle; a review is created for every active employee.
- Employees and managers set weighted goals: OKRs (measured by key results) or KPIs
  (one indicator with a target). Progress is capped at 100 % per goal and weighted per
  employee. Goals are locked when the cycle closes.
- The employee writes a self-appraisal; the manager's rating (1–5) completes the review.
  The employee sees the manager's rating and comment only after completion.
- 360-degree feedback: the employee asks colleagues, reports and their manager. Results
  are shown to the reviewee, the manager and HR only aggregated, only from
  ``feedback_anonymity_threshold`` answers, and never with names (NFR-PRV-06). Groups
  (peers, reports, manager) are shown separately only when the group itself reaches the
  threshold, so a single manager's answer is never singled out.
- Continuous feedback (recognition or development notes) can be given at any time.

Access: an employee sees their own data, a manager their direct reports', HR everyone's.
Events: ``review.completed``, ``feedback.requested``, ``feedback.given``.
"""

import random
from datetime import date

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.employees import service as employees
from app.database import fold, utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.platform.users import service as users
from app.talent.performance import repository as repo
from app.talent.performance.models import (
    CycleStatus,
    FeedbackNote,
    FeedbackRequest,
    FeedbackStatus,
    Goal,
    GoalKind,
    KeyResult,
    Relationship,
    Review,
    ReviewCycle,
    ReviewStatus,
)
from app.talent.performance.schemas import (
    Colleague,
    CycleCreate,
    CycleOut,
    FeedbackResults,
    FeedbackTask,
    GoalCreate,
    GoalOut,
    GroupResult,
    KeyResultOut,
    NoteCreate,
    NoteOut,
    RatingFact,
    ReviewOut,
)


# ---------- Access ----------

def _me(db: Session, user):
    return employees.viewer_record(db, user)


def _relation(db: Session, user, employee) -> str | None:
    """How the user relates to an employee: self, manager, hr, or None."""
    if employee.user_id == user.id:
        return "self"
    me = _me(db, user)
    if me is not None and employee.manager_id == me.id:
        return "manager"
    if user.has_any_role(Role.HR):
        return "hr"
    return None


def _require_view(db: Session, user, employee) -> str:
    relation = _relation(db, user, employee)
    if relation is None:
        raise PermissionDenied("You can only see your own, your direct reports' or (HR) everyone's performance data")
    return relation


def _open_cycle(db: Session, cycle_id: int) -> ReviewCycle:
    cycle = repo.get_cycle(db, cycle_id)
    if cycle is None:
        raise NotFound("Review cycle not found")
    if cycle.status != CycleStatus.OPEN:
        raise Conflict("This review cycle is closed")
    return cycle


# ---------- Cycles ----------

def _cycle_out(db: Session, cycle: ReviewCycle) -> CycleOut:
    reviews = repo.reviews(db, cycle.id)
    return CycleOut(id=cycle.id, name=cycle.name, start_date=cycle.start_date, end_date=cycle.end_date,
                    status=cycle.status, reviews=len(reviews),
                    completed=sum(1 for r in reviews if r.status == ReviewStatus.COMPLETED))


def list_cycles(db: Session) -> list[CycleOut]:
    return [_cycle_out(db, c) for c in repo.cycles(db)]


def open_cycle(db: Session, actor, data: CycleCreate) -> CycleOut:
    if repo.find_cycle(db, data.name):
        raise Conflict(f'A review cycle named "{data.name}" already exists')
    cycle = repo.add(db, ReviewCycle(name=data.name, start_date=data.start_date, end_date=data.end_date))
    people = [e for e in employees.employed_in(db, data.start_date, data.end_date) if e.is_active]
    db.add_all(Review(cycle_id=cycle.id, employee_id=e.id) for e in people)
    audit.record(db, "review_cycle.opened", actor, "review_cycle", cycle.id, f"{cycle.name}: {len(people)} reviews")
    db.commit()
    return _cycle_out(db, cycle)


def close_cycle(db: Session, actor, cycle_id: int) -> CycleOut:
    cycle = _open_cycle(db, cycle_id)
    cycle.status = CycleStatus.CLOSED
    audit.record(db, "review_cycle.closed", actor, "review_cycle", cycle.id, cycle.name)
    db.commit()
    return _cycle_out(db, cycle)


# ---------- Goals (FR-TAL-09) ----------

def _ratio(current: float, target: float | None) -> float:
    return min(current / target, 1.0) if target else 0.0


def progress(goal: Goal) -> float:
    if goal.kind == GoalKind.KPI:
        return _ratio(goal.current_value, goal.target_value)
    results = goal.key_results
    return sum(_ratio(kr.current, kr.target) for kr in results) / len(results) if results else 0.0


def weighted_progress(goals: list[Goal]) -> int | None:
    total = sum(g.weight for g in goals)
    return round(100 * sum(g.weight * progress(g) for g in goals) / total) if total else None


def _goal_out(goal: Goal, can_edit: bool) -> GoalOut:
    return GoalOut(
        id=goal.id, cycle_id=goal.cycle_id, employee_id=goal.employee_id, title=goal.title,
        description=goal.description, kind=goal.kind, weight=goal.weight, target_value=goal.target_value,
        current_value=goal.current_value, unit=goal.unit, progress=round(100 * progress(goal)),
        key_results=[KeyResultOut(id=kr.id, title=kr.title, target=kr.target, current=kr.current,
                                  progress=round(100 * _ratio(kr.current, kr.target))) for kr in goal.key_results],
        created_by_name=goal.created_by_name, can_edit=can_edit)


def list_goals(db: Session, user, cycle_id: int, employee_id: int | None) -> list[GoalOut]:
    employee = employees.get(db, employee_id) if employee_id else employees.get_own(db, user)
    _require_view(db, user, employee)
    cycle = repo.get_cycle(db, cycle_id)
    if cycle is None:
        raise NotFound("Review cycle not found")
    editable = cycle.status == CycleStatus.OPEN
    return [_goal_out(g, editable) for g in repo.goals(db, cycle.id, employee.id)]


def create_goal(db: Session, user, data: GoalCreate) -> GoalOut:
    cycle = _open_cycle(db, data.cycle_id)
    employee = employees.get(db, data.employee_id) if data.employee_id else employees.get_own(db, user)
    _require_view(db, user, employee)
    if not employee.is_active:
        raise Conflict("A former employee cannot get new goals")
    goal = repo.add(db, Goal(
        cycle_id=cycle.id, employee_id=employee.id, title=data.title, description=data.description, kind=data.kind,
        weight=data.weight, target_value=data.target_value if data.kind == GoalKind.KPI else None,
        unit=data.unit, created_by_name=user.full_name,
        key_results=[KeyResult(title=k.title, target=k.target, current=k.current) for k in data.key_results]
        if data.kind == GoalKind.OKR else []))
    audit.record(db, "goal.created", user, "employee", employee.id, goal.title)
    db.commit()
    db.refresh(goal)
    return _goal_out(goal, True)


def _editable_goal(db: Session, user, goal_id: int) -> Goal:
    goal = repo.get_goal(db, goal_id)
    if goal is None:
        raise NotFound("Goal not found")
    _require_view(db, user, employees.get(db, goal.employee_id))
    _open_cycle(db, goal.cycle_id)
    return goal


def update_goal(db: Session, user, goal_id: int, changes: dict) -> GoalOut:
    goal = _editable_goal(db, user, goal_id)
    if goal.kind == GoalKind.OKR:
        changes.pop("target_value", None)
        changes.pop("current_value", None)
    for field, value in changes.items():
        if value is not None or field == "description":
            setattr(goal, field, value)
    audit.record(db, "goal.updated", user, "employee", goal.employee_id, goal.title)
    db.commit()
    return _goal_out(goal, True)


def update_key_result(db: Session, user, kr_id: int, current: float) -> GoalOut:
    kr = repo.get_key_result(db, kr_id)
    if kr is None:
        raise NotFound("Key result not found")
    goal = _editable_goal(db, user, kr.goal_id)
    kr.current = current
    db.commit()
    db.refresh(goal)
    return _goal_out(goal, True)


def delete_goal(db: Session, user, goal_id: int) -> None:
    goal = _editable_goal(db, user, goal_id)
    audit.record(db, "goal.deleted", user, "employee", goal.employee_id, goal.title)
    repo.delete(db, goal)
    db.commit()


def goal_progress(db: Session, cycle_id: int) -> dict[int, int]:
    """``{employee_id: weighted goal progress in percent}`` for a cycle (Module 3)."""
    by_employee: dict[int, list[Goal]] = {}
    for goal in repo.goals(db, cycle_id):
        by_employee.setdefault(goal.employee_id, []).append(goal)
    return {eid: weighted_progress(goals) for eid, goals in by_employee.items()}


def current_goal_progress(db: Session) -> tuple[str | None, dict[int, int]]:
    """The open review cycle that started last and the weighted goal progress per employee in it (Module 3)."""
    cycle = next((c for c in repo.cycles(db) if c.status == CycleStatus.OPEN), None)
    return (cycle.name, goal_progress(db, cycle.id)) if cycle else (None, {})


# ---------- Reviews (FR-TAL-10) ----------

def _review_out(db: Session, user, review: Review, relation: str) -> ReviewOut:
    employee = employees.get(db, review.employee_id)
    completed = review.status == ReviewStatus.COMPLETED
    show_manager_part = relation != "self" or completed
    open_cycle = review.cycle.status == CycleStatus.OPEN
    return ReviewOut(
        id=review.id, cycle_id=review.cycle_id, cycle_name=review.cycle.name, cycle_status=review.cycle.status,
        employee_id=employee.id, employee_name=employee.full_name, position_title=employee.position.title,
        status=review.status, self_rating=review.self_rating, self_comment=review.self_comment,
        self_submitted_at=review.self_submitted_at,
        manager_rating=review.manager_rating if show_manager_part else None,
        manager_comment=review.manager_comment if show_manager_part else None,
        manager_name=review.manager_name if show_manager_part else None,
        completed_at=review.completed_at,
        goal_progress=weighted_progress(repo.goals(db, review.cycle_id, employee.id)),
        feedback_requested=len(repo.feedback_for_review(db, review.id)),
        can_self_assess=relation == "self" and open_cycle and review.status == ReviewStatus.SELF,
        can_manager_assess=relation == "manager" and open_cycle and not completed,
        can_request_feedback=relation == "self" and open_cycle and not completed)


def _get_review(db: Session, user, review_id: int) -> tuple[Review, str]:
    review = repo.get_review(db, review_id)
    if review is None:
        raise NotFound("Review not found")
    return review, _require_view(db, user, employees.get(db, review.employee_id))


def list_reviews(db: Session, user, cycle_id: int, scope: str = "mine") -> list[ReviewOut]:
    """``mine``: own review; ``team``: direct reports' reviews; ``all``: every review (HR)."""
    cycle = repo.get_cycle(db, cycle_id)
    if cycle is None:
        raise NotFound("Review cycle not found")
    me = _me(db, user)
    if scope == "all":
        if not user.has_any_role(Role.HR):
            raise PermissionDenied("Only HR can see every review")
        reviews = repo.reviews(db, cycle.id)
    elif scope == "team":
        reports = [e.id for e in employees.direct_reports(db, me)] if me else []
        reviews = repo.reviews(db, cycle.id, reports)
    else:
        if me is None:
            return []
        own = repo.find_review(db, cycle.id, me.id)
        if own is None and cycle.status == CycleStatus.OPEN and me.is_active:
            own = repo.add(db, Review(cycle_id=cycle.id, employee_id=me.id))  # hired after the cycle opened
            db.commit()
        reviews = [own] if own else []
    return [_review_out(db, user, r, _relation(db, user, employees.get(db, r.employee_id)) or "hr") for r in reviews]


def get_review(db: Session, user, review_id: int) -> ReviewOut:
    review, relation = _get_review(db, user, review_id)
    return _review_out(db, user, review, relation)


def self_assess(db: Session, user, review_id: int, rating: int, comment: str | None) -> ReviewOut:
    review, relation = _get_review(db, user, review_id)
    if relation != "self":
        raise PermissionDenied("Only the employee writes the self-appraisal")
    _open_cycle(db, review.cycle_id)
    if review.status != ReviewStatus.SELF:
        raise Conflict("The self-appraisal has already been submitted")
    review.self_rating, review.self_comment, review.self_submitted_at = rating, comment, utcnow()
    review.status = ReviewStatus.MANAGER
    audit.record(db, "review.self_submitted", user, "employee", review.employee_id, review.cycle.name)
    db.commit()
    return _review_out(db, user, review, relation)


def manager_assess(db: Session, user, review_id: int, rating: int, comment: str | None) -> ReviewOut:
    review, relation = _get_review(db, user, review_id)
    if relation != "manager":
        raise PermissionDenied("Only the employee's manager completes the review")
    _open_cycle(db, review.cycle_id)
    if review.status == ReviewStatus.COMPLETED:
        raise Conflict("This review is already completed")
    review.manager_rating, review.manager_comment, review.manager_name = rating, comment, user.full_name
    review.status, review.completed_at = ReviewStatus.COMPLETED, utcnow()
    employee = employees.get(db, review.employee_id)
    audit.record(db, "review.completed", user, "employee", employee.id, f"{review.cycle.name}: {rating}/5")
    bus.publish("review.completed", db=db, actor=user, review_id=review.id, employee_id=employee.id,
                user_id=employee.user_id, rating=rating, cycle_name=review.cycle.name)
    db.commit()
    return _review_out(db, user, review, relation)


def latest_ratings(db: Session) -> dict[int, int]:
    """``{employee_id: final rating}`` from each employee's most recent completed review (Modules 2.5 and 3)."""
    ratings: dict[int, int] = {}
    for review in repo.completed_reviews(db):
        ratings.setdefault(review.employee_id, review.manager_rating)
    return ratings


def rating_history(db: Session) -> list[RatingFact]:
    """Every final rating with the day it became known, newest first (Module 3: attrition prediction
    reads the rating a person had at any point in the past)."""
    return [RatingFact(employee_id=r.employee_id, rating=r.manager_rating,
                       known_from=(r.completed_at.astimezone().date() if r.completed_at else r.cycle.end_date))
            for r in repo.completed_reviews(db) if r.manager_rating is not None]


# ---------- 360-degree feedback (FR-TAL-11, NFR-PRV-06) ----------

def _relationship(reviewee, reviewer) -> str:
    if reviewee.manager_id == reviewer.id:
        return Relationship.MANAGER
    if reviewer.manager_id == reviewee.id:
        return Relationship.REPORT
    return Relationship.PEER


def request_feedback(db: Session, user, review_id: int, reviewer_ids: list[int]) -> ReviewOut:
    review, relation = _get_review(db, user, review_id)
    if relation != "self":
        raise PermissionDenied("Only the reviewee asks for 360-degree feedback")
    _open_cycle(db, review.cycle_id)
    if review.status == ReviewStatus.COMPLETED:
        raise Conflict("This review is already completed")
    me = employees.get(db, review.employee_id)
    asked = {f.reviewer_id for f in repo.feedback_for_review(db, review.id)}
    for reviewer_id in dict.fromkeys(reviewer_ids):
        reviewer = employees.get(db, reviewer_id)
        if reviewer.id == me.id:
            raise ValidationFailed("You cannot give feedback to yourself")
        if not reviewer.is_active:
            raise ValidationFailed(f"{reviewer.full_name} is a former employee")
        if reviewer.user_id in asked:
            continue
        request = repo.add(db, FeedbackRequest(review_id=review.id, reviewer_id=reviewer.user_id,
                                               relationship_=_relationship(me, reviewer)))
        bus.publish("feedback.requested", db=db, actor=user, request_id=request.id,
                    reviewer_user_id=reviewer.user_id, reviewee_name=me.full_name)
    audit.record(db, "feedback.requested", user, "employee", me.id, f"{len(reviewer_ids)} reviewer(s)")
    db.commit()
    return _review_out(db, user, review, relation)


def my_feedback_tasks(db: Session, user) -> list[FeedbackTask]:
    return [FeedbackTask(id=f.id, review_id=f.review_id,
                         reviewee_name=employees.get(db, f.review.employee_id).full_name,
                         cycle_name=f.review.cycle.name, relationship=f.relationship_, status=f.status,
                         requested_at=f.created_at)
            for f in repo.feedback_of_reviewer(db, user.id)]


def _own_request(db: Session, user, request_id: int) -> FeedbackRequest:
    request = repo.get_feedback_request(db, request_id)
    if request is None or request.reviewer_id != user.id:
        raise NotFound("Feedback request not found")
    _open_cycle(db, request.review.cycle_id)
    if request.status != FeedbackStatus.PENDING:
        raise Conflict("You have already answered this request")
    return request


def answer_feedback(db: Session, user, request_id: int, rating: int, strengths: str | None,
                    improvements: str | None) -> None:
    request = _own_request(db, user, request_id)
    request.rating, request.strengths, request.improvements = rating, strengths, improvements
    request.status, request.submitted_at = FeedbackStatus.SUBMITTED, utcnow()
    db.commit()  # deliberately not audited with details: answers are anonymous


def decline_feedback(db: Session, user, request_id: int) -> None:
    request = _own_request(db, user, request_id)
    request.status = FeedbackStatus.DECLINED
    db.commit()


def feedback_results(db: Session, settings: Settings, user, review_id: int) -> FeedbackResults:
    review, _ = _get_review(db, user, review_id)
    requests = repo.feedback_for_review(db, review.id)
    answered = [r for r in requests if r.status == FeedbackStatus.SUBMITTED]
    threshold = settings.talent.feedback_anonymity_threshold
    visible = len(answered) >= threshold
    asked = sorted(users.get(db, r.reviewer_id).full_name for r in requests)  # names only, never their answers
    groups = []
    strengths, improvements = [], []
    average = None
    if visible:
        average = round(sum(r.rating for r in answered) / len(answered), 2)
        for relationship in Relationship:
            members = [r for r in answered if r.relationship_ == relationship]
            if len(members) >= threshold:
                groups.append(GroupResult(relationship=relationship, answers=len(members),
                                          average_rating=round(sum(r.rating for r in members) / len(members), 2)))
        strengths = [r.strengths for r in answered if r.strengths]
        improvements = [r.improvements for r in answered if r.improvements]
        random.shuffle(strengths)  # the order must not reveal who wrote what
        random.shuffle(improvements)
    return FeedbackResults(reviewers_asked=asked, answered=len(answered), threshold=threshold, visible=visible,
                           average_rating=average, groups=groups, strengths=strengths, improvements=improvements)


# ---------- Continuous feedback (FR-TAL-12) ----------

def _note_out(db: Session, note: FeedbackNote) -> NoteOut:
    return NoteOut(id=note.id, to_employee_id=note.to_employee_id,
                   to_name=employees.get(db, note.to_employee_id).full_name, from_name=note.from_name,
                   kind=note.kind, text=note.text, created_at=note.created_at)


def give_note(db: Session, user, data: NoteCreate) -> NoteOut:
    employee = employees.get(db, data.employee_id)
    if employee.user_id == user.id:
        raise ValidationFailed("You cannot give feedback to yourself")
    if not employee.is_active:
        raise ValidationFailed("You can only give feedback to current employees")
    note = repo.add(db, FeedbackNote(to_employee_id=employee.id, from_user_id=user.id, from_name=user.full_name,
                                     kind=data.kind, text=data.text))
    bus.publish("feedback.given", db=db, actor=user, user_id=employee.user_id, from_name=user.full_name,
                kind=data.kind)
    db.commit()
    return _note_out(db, note)


def list_notes(db: Session, user, employee_id: int | None = None, given: bool = False) -> list[NoteOut]:
    """Notes I received (default), notes I gave, or one employee's notes (the manager and HR)."""
    if given:
        return [_note_out(db, n) for n in repo.notes_for(db, None, from_user_id=user.id)]
    employee = employees.get(db, employee_id) if employee_id else employees.get_own(db, user)
    _require_view(db, user, employee)
    return [_note_out(db, n) for n in repo.notes_for(db, [employee.id])]


def colleagues(db: Session, query: str | None) -> list[Colleague]:
    """Active colleagues by name, for 360 requests and feedback notes. Shows only what the
    organization chart already shows to every employee (FR-CORE-05)."""
    flat: list[Colleague] = []

    def walk(nodes):
        for n in nodes:
            flat.append(Colleague(employee_id=n.id, full_name=n.full_name, position_title=n.position_title,
                                  department_name=n.department_name))
            walk(n.reports)

    walk(employees.people_chart(db))
    q = fold((query or "").strip())
    found = [c for c in flat if q in fold(c.full_name)] if q else flat
    return sorted(found, key=lambda c: fold(c.full_name))[:20]
