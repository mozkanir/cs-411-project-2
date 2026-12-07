from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.scenarios.models import Scenario, ScenarioStatus


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def get(db: Session, scenario_id: int) -> Scenario | None:
    return db.get(Scenario, scenario_id)


def find_by_name(db: Session, name: str) -> Scenario | None:
    return db.scalar(select(Scenario).where(func.lower(Scenario.name) == name.lower()))


def list_all(db: Session) -> list[Scenario]:
    """Waiting for a decision first, then drafts, accepted and rejected; newest first within each group."""
    order = {ScenarioStatus.SUBMITTED: 0, ScenarioStatus.DRAFT: 1, ScenarioStatus.ACCEPTED: 2,
             ScenarioStatus.REJECTED: 3}
    items = list(db.scalars(select(Scenario).order_by(Scenario.updated_at.desc(), Scenario.id.desc())))
    return sorted(items, key=lambda s: order.get(s.status, 4))


def by_ids(db: Session, ids: list[int]) -> list[Scenario]:
    found = {s.id: s for s in db.scalars(select(Scenario).where(Scenario.id.in_(ids)))}
    return [found[i] for i in ids if i in found]
