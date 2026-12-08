"""Decision support API (FR-AI-15…18).

HR, managers and recruiters ask for memos and decide on them; the service checks which ones they may see. The oversight
report contains counts only and is also open to executives.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.ai.decisions import service
from app.ai.decisions.models import ContextType, RecommendationStatus
from app.ai.decisions.schemas import (
    ContextOut,
    DecisionIn,
    OversightReport,
    RecommendationDetail,
    RecommendationIn,
    RecommendationOut,
)
from app.ai.llm.dependencies import get_llm
from app.ai.llm.gateway import LLMGateway
from app.config import Settings, get_app_settings
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import Role

router = APIRouter(prefix="/api/recommendations", tags=["decision support"])

deciders = require_role(Role.HR, Role.MANAGER, Role.RECRUITER)
overseers = require_role(Role.HR, Role.EXECUTIVE)


@router.get("/contexts", response_model=list[ContextOut])
def contexts(db: Session = Depends(get_db), user=Depends(deciders)):
    """The questions the user can ask, and about what."""
    return service.contexts(db, user)


@router.get("/oversight", response_model=OversightReport)
def oversight(months: int = Query(12, ge=1, le=60), db: Session = Depends(get_db), _user=Depends(overseers)):
    return service.oversight(db, months)


@router.get("", response_model=Page[RecommendationOut])
def recommendations(context: ContextType | None = None, status: RecommendationStatus | None = None,
                    params: PageParams = Depends(page_params), db: Session = Depends(get_db),
                    user=Depends(deciders)):
    items, total = service.search(db, user, params, context, status)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("", response_model=RecommendationDetail, status_code=201)
def create(body: RecommendationIn, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           llm: LLMGateway = Depends(get_llm), user=Depends(deciders)):
    return service.create(db, settings, llm, user, body)


@router.get("/{recommendation_id}", response_model=RecommendationDetail)
def detail(recommendation_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
           user=Depends(deciders)):
    return service.detail(db, settings, user, recommendation_id)


@router.post("/{recommendation_id}/decision", response_model=RecommendationDetail)
def decide(recommendation_id: int, body: DecisionIn, db: Session = Depends(get_db),
           settings: Settings = Depends(get_app_settings), user=Depends(deciders)):
    """Records the decision. Nothing else changes: ``next_step`` leads to the page where it is carried out."""
    return service.decide(db, settings, user, recommendation_id, body)
