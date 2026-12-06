"""Business figures (FR-ANL-07): monthly revenue for the productivity indicators.

Executives and HR enter one figure per month once it has ended; a month can be corrected
later. Every change is audited.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.analytics.business import repository as repo
from app.analytics.business.models import BusinessFigure
from app.analytics.business.schemas import FigureIn
from app.errors import NotFound, ValidationFailed
from app.platform.audit import service as audit


def list_figures(db: Session, year: int | None = None) -> list[BusinessFigure]:
    return repo.list_all(db, year)


def save(db: Session, actor, year: int, month: int, data: FigureIn) -> BusinessFigure:
    if not 1 <= month <= 12 or not 2000 <= year <= 2100:
        raise ValidationFailed("Give a valid year and month")
    if date(year, month, 1) > date.today().replace(day=1) - timedelta(days=1):
        raise ValidationFailed("Figures can only be entered for a month that has ended")
    figure = repo.find(db, year, month)
    if figure is None:
        figure = repo.add(db, BusinessFigure(year=year, month=month, revenue=data.revenue))
    figure.revenue, figure.note, figure.updated_by_name = data.revenue, data.note, actor.full_name
    audit.record(db, "business_figure.saved", actor, "business_figure", figure.id, f"{year}-{month:02d}")
    db.commit()
    db.refresh(figure)
    return figure


def delete(db: Session, actor, year: int, month: int) -> None:
    figure = repo.find(db, year, month)
    if figure is None:
        raise NotFound("No figures for this month")
    audit.record(db, "business_figure.deleted", actor, "business_figure", figure.id, f"{year}-{month:02d}")
    db.delete(figure)
    db.commit()


def revenue_by_month(db: Session, first: tuple[int, int], last: tuple[int, int]) -> dict[tuple[int, int], Decimal]:
    """``{(year, month): revenue}`` for the months that have figures."""
    return {(f.year, f.month): f.revenue for f in repo.between(db, first, last)}
