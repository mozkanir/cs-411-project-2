from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core_hr.organization.models import Department, Position


# ---------- Departments ----------

def get_department(db: Session, department_id: int) -> Department | None:
    return db.get(Department, department_id)


def find_department_by(db: Session, *, name: str | None = None, code: str | None = None) -> Department | None:
    if name is not None:
        return db.scalar(select(Department).where(func.lower(Department.name) == name.lower()))
    return db.scalar(select(Department).where(Department.code == code))


def list_departments(db: Session) -> list[Department]:
    return list(db.scalars(select(Department).order_by(Department.name)).all())


def count_children(db: Session, department_id: int) -> int:
    return db.scalar(select(func.count()).where(Department.parent_id == department_id))


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)


# ---------- Positions ----------

def get_position(db: Session, position_id: int) -> Position | None:
    return db.get(Position, position_id)


def find_position(db: Session, department_id: int, title: str) -> Position | None:
    return db.scalar(
        select(Position).where(Position.department_id == department_id, func.lower(Position.title) == title.lower())
    )


def list_positions(db: Session, department_id: int | None = None) -> list[Position]:
    stmt = select(Position).order_by(Position.title)
    if department_id is not None:
        stmt = stmt.where(Position.department_id == department_id)
    return list(db.scalars(stmt).all())


def count_positions(db: Session, department_id: int) -> int:
    return db.scalar(select(func.count()).where(Position.department_id == department_id))
