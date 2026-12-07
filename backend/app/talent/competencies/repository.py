from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.talent.competencies.models import Competency, EmployeeCompetency, PositionCompetency


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def get(db: Session, competency_id: int) -> Competency | None:
    return db.get(Competency, competency_id)


def find_by_name(db: Session, name: str) -> Competency | None:
    return db.scalar(select(Competency).where(func.lower(Competency.name) == name.lower()))


def list_all(db: Session) -> list[Competency]:
    return list(db.scalars(select(Competency).order_by(Competency.category, Competency.name)))


def in_use(db: Session, competency_id: int) -> bool:
    for model in (PositionCompetency, EmployeeCompetency):
        if db.scalar(select(model.id).where(model.competency_id == competency_id).limit(1)):
            return True
    return False


def delete_entity(db: Session, entity) -> None:
    db.delete(entity)
    db.flush()


def position_requirements(db: Session, position_id: int) -> list[PositionCompetency]:
    return list(db.scalars(select(PositionCompetency).where(PositionCompetency.position_id == position_id)))


def replace_position_requirements(db: Session, position_id: int, rows: list[PositionCompetency]) -> None:
    db.execute(delete(PositionCompetency).where(PositionCompetency.position_id == position_id))
    db.add_all(rows)
    db.flush()


def employee_levels(db: Session, employee_id: int) -> list[EmployeeCompetency]:
    return list(db.scalars(select(EmployeeCompetency).where(EmployeeCompetency.employee_id == employee_id)))


def employee_level(db: Session, employee_id: int, competency_id: int) -> EmployeeCompetency | None:
    return db.scalar(select(EmployeeCompetency).where(EmployeeCompetency.employee_id == employee_id,
                                                      EmployeeCompetency.competency_id == competency_id))


def all_employee_levels(db: Session) -> list[EmployeeCompetency]:
    return list(db.scalars(select(EmployeeCompetency)))


def all_position_requirements(db: Session) -> list[PositionCompetency]:
    return list(db.scalars(select(PositionCompetency)))


def latest_assessments(db: Session) -> list[tuple[int, object]]:
    """(employee id, time of the latest change of any of their levels)."""
    return list(db.execute(select(EmployeeCompetency.employee_id, func.max(EmployeeCompetency.updated_at))
                           .group_by(EmployeeCompetency.employee_id)).all())
