from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.talent.career.models import CareerPath, CareerPathStep, CriticalPosition, PotentialRating, Successor


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def paths(db: Session) -> list[CareerPath]:
    return list(db.scalars(select(CareerPath).order_by(CareerPath.name)))


def get_path(db: Session, path_id: int) -> CareerPath | None:
    return db.get(CareerPath, path_id)


def find_path(db: Session, name: str) -> CareerPath | None:
    return db.scalar(select(CareerPath).where(func.lower(CareerPath.name) == name.lower()))


def paths_with_position(db: Session, position_id: int) -> list[CareerPath]:
    return list(db.scalars(select(CareerPath).join(CareerPathStep)
                           .where(CareerPathStep.position_id == position_id).order_by(CareerPath.name)))


def latest_potentials(db: Session) -> dict[int, PotentialRating]:
    latest: dict[int, PotentialRating] = {}
    for rating in db.scalars(select(PotentialRating).order_by(PotentialRating.created_at, PotentialRating.id)):
        latest[rating.employee_id] = rating
    return latest


def critical_positions(db: Session) -> list[CriticalPosition]:
    return list(db.scalars(select(CriticalPosition).order_by(CriticalPosition.id)))


def get_critical(db: Session, critical_id: int) -> CriticalPosition | None:
    return db.get(CriticalPosition, critical_id)


def critical_for(db: Session, position_id: int) -> CriticalPosition | None:
    return db.scalar(select(CriticalPosition).where(CriticalPosition.position_id == position_id))


def get_successor(db: Session, successor_id: int) -> Successor | None:
    return db.get(Successor, successor_id)
