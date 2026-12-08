"""Engagement API (FR-AI-19…23): surveys, the dashboard and recognition programs."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai.engagement import recognition, service
from app.ai.engagement.schemas import (
    Announcement,
    CampaignIn,
    CampaignOut,
    EngagementDashboard,
    MySurvey,
    NominationIn,
    NominationOut,
    Nominee,
    ResponseIn,
    SurveyIn,
    SurveyOut,
    SurveyResults,
    WallEntry,
)
from app.ai.llm.dependencies import get_llm
from app.ai.llm.gateway import LLMGateway
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

survey_router = APIRouter(prefix="/api/surveys", tags=["surveys"])
router = APIRouter(prefix="/api/engagement", tags=["engagement"])
recognition_router = APIRouter(prefix="/api/recognition", tags=["recognition programs"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)
readers = require_role(Role.HR, Role.EXECUTIVE, Role.MANAGER)
nominators = require_role(Role.EMPLOYEE, Role.MANAGER)


# ---------- Surveys ----------

@survey_router.get("", response_model=list[SurveyOut])
def surveys(db: Session = Depends(get_db), _hr=Depends(hr_only)):
    return service.list_surveys(db)


@survey_router.post("", response_model=SurveyOut, status_code=201)
def create_survey(body: SurveyIn, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.create(db, hr, body)


@survey_router.get("/mine", response_model=list[MySurvey])
def my_surveys(db: Session = Depends(get_db), user=Depends(staff)):
    """Open surveys the user is invited to."""
    return service.my_surveys(db, user)


@survey_router.get("/{survey_id}", response_model=SurveyOut)
def survey(survey_id: int, db: Session = Depends(get_db), _hr=Depends(hr_only)):
    return service.get_survey(db, survey_id)


@survey_router.put("/{survey_id}", response_model=SurveyOut)
def change_survey(survey_id: int, body: SurveyIn, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.change(db, hr, survey_id, body)


@survey_router.delete("/{survey_id}", status_code=204)
def delete_survey(survey_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    service.delete(db, hr, survey_id)


@survey_router.post("/{survey_id}/publish", response_model=SurveyOut)
def publish(survey_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
            hr=Depends(hr_only)):
    return service.publish(db, settings, hr, survey_id)


@survey_router.post("/{survey_id}/close", response_model=SurveyOut)
def close(survey_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.close(db, hr, survey_id)


@survey_router.post("/{survey_id}/analyse", response_model=SurveyOut)
def analyse(survey_id: int, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
            llm: LLMGateway = Depends(get_llm), hr=Depends(hr_only)):
    """Classify the next free texts of an ended survey; repeat until ``texts_to_analyse`` is 0."""
    return service.analyse(db, settings, llm, hr, survey_id)


@survey_router.post("/{survey_id}/responses", status_code=204)
def submit(survey_id: int, body: ResponseIn, db: Session = Depends(get_db), user=Depends(staff)):
    """Answer a survey, anonymously and once."""
    service.submit(db, user, survey_id, body)


@survey_router.get("/{survey_id}/results", response_model=SurveyResults)
def results(survey_id: int, db: Session = Depends(get_db), user=Depends(readers)):
    return service.survey_results(db, user, survey_id)


# ---------- Dashboard ----------

@router.get("", response_model=EngagementDashboard)
def dashboard(db: Session = Depends(get_db), user=Depends(readers)):
    """HR and executives: the company; managers: the departments that report to them completely."""
    return service.dashboard(db, user)


# ---------- Recognition programs ----------

@recognition_router.get("/wall", response_model=list[WallEntry])
def wall(db: Session = Depends(get_db), _user=Depends(staff)):
    return recognition.wall(db)


@recognition_router.get("/campaigns", response_model=list[CampaignOut])
def campaigns(db: Session = Depends(get_db), user=Depends(staff)):
    return recognition.list_campaigns(db, user)


@recognition_router.post("/campaigns", response_model=CampaignOut, status_code=201)
def create_campaign(body: CampaignIn, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return recognition.create(db, hr, body)


@recognition_router.delete("/campaigns/{campaign_id}", status_code=204)
def delete_campaign(campaign_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    recognition.delete(db, hr, campaign_id)


@recognition_router.get("/campaigns/{campaign_id}/nominees", response_model=list[Nominee])
def nominees(campaign_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return recognition.nominees(db, hr, campaign_id)


@recognition_router.post("/campaigns/{campaign_id}/nominations", response_model=NominationOut, status_code=201)
def nominate(campaign_id: int, body: NominationIn, db: Session = Depends(get_db), user=Depends(nominators)):
    return recognition.nominate(db, user, campaign_id, body)


@recognition_router.get("/nominations/mine", response_model=list[NominationOut])
def my_nominations(db: Session = Depends(get_db), user=Depends(staff)):
    return recognition.my_nominations(db, user)


@recognition_router.post("/campaigns/{campaign_id}/announce", response_model=CampaignOut)
def announce(campaign_id: int, body: Announcement, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return recognition.announce(db, hr, campaign_id, body)
