from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.business.models import BusinessFigure


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def find(db: Session, year: int, month: int) -> BusinessFigure | None:
    return db.scalar(select(BusinessFigure).where(BusinessFigure.year == year, BusinessFigure.month == month))


def list_all(db: Session, year: int | None = None) -> list[BusinessFigure]:
    stmt = select(BusinessFigure).order_by(BusinessFigure.year.desc(), BusinessFigure.month.desc())
    if year is not None:
        stmt = stmt.where(BusinessFigure.year == year)
    return list(db.scalars(stmt))


def between(db: Session, first: tuple[int, int], last: tuple[int, int]) -> list[BusinessFigure]:
    index = BusinessFigure.year * 12 + BusinessFigure.month
    return list(db.scalars(select(BusinessFigure).where(index >= first[0] * 12 + first[1],
                                                        index <= last[0] * 12 + last[1])))
