"""Business figures API (FR-ANL-07). Revenue is company-confidential: HR and executives only."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.analytics.business import service
from app.analytics.business.schemas import FigureIn, FigureOut
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/analytics/business-figures", tags=["analytics"])

finance = require_role(Role.HR, Role.EXECUTIVE)


@router.get("", response_model=list[FigureOut])
def list_figures(year: int | None = Query(None, ge=2000, le=2100), db: Session = Depends(get_db),
                 _user=Depends(finance)):
    return service.list_figures(db, year)


@router.put("/{year}/{month}", response_model=FigureOut)
def save_figure(year: int, month: int, body: FigureIn, db: Session = Depends(get_db), user=Depends(finance)):
    return service.save(db, user, year, month, body)


@router.delete("/{year}/{month}", status_code=204)
def delete_figure(year: int, month: int, db: Session = Depends(get_db), user=Depends(finance)):
    service.delete(db, user, year, month)
