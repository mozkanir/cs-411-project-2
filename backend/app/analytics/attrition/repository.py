from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.analytics.attrition.models import AttritionModelRun, AttritionScore, RetentionAction, RunStatus


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def active_run(db: Session) -> AttritionModelRun | None:
    return db.scalar(select(AttritionModelRun).where(AttritionModelRun.status == RunStatus.ACTIVE)
                     .order_by(AttritionModelRun.id.desc()))


def runs(db: Session) -> list[AttritionModelRun]:
    """Newest first."""
    return list(db.scalars(select(AttritionModelRun).order_by(AttritionModelRun.as_of.desc(),
                                                              AttritionModelRun.id.desc())))


def previous_run(db: Session, run: AttritionModelRun) -> AttritionModelRun | None:
    """The newest run before ``run`` that still has its scores."""
    return db.scalar(select(AttritionModelRun).where(AttritionModelRun.id != run.id,
                                                     AttritionModelRun.scores_deleted.is_(False),
                                                     AttritionModelRun.as_of <= run.as_of)
                     .order_by(AttritionModelRun.as_of.desc(), AttritionModelRun.id.desc()))


def scores(db: Session, run_id: int) -> list[AttritionScore]:
    return list(db.scalars(select(AttritionScore).where(AttritionScore.run_id == run_id)))


def scores_of(db: Session, employee_id: int) -> list[tuple[AttritionScore, AttritionModelRun]]:
    return list(db.execute(select(AttritionScore, AttritionModelRun).join(AttritionModelRun)
                           .where(AttritionScore.employee_id == employee_id)
                           .order_by(AttritionModelRun.as_of)).all())


def delete_scores(db: Session, run_ids: list[int]) -> None:
    if run_ids:
        db.execute(delete(AttritionScore).where(AttritionScore.run_id.in_(run_ids)))


def actions(db: Session, employee_ids=None, status: str | None = None) -> list[RetentionAction]:
    stmt = select(RetentionAction)
    if employee_ids is not None:
        stmt = stmt.where(RetentionAction.employee_id.in_(list(employee_ids)))
    if status:
        stmt = stmt.where(RetentionAction.status == status)
    return list(db.scalars(stmt.order_by(RetentionAction.due_date, RetentionAction.id)))


def get_action(db: Session, action_id: int) -> RetentionAction | None:
    return db.get(RetentionAction, action_id)
