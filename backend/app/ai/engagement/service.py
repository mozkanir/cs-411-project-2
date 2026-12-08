"""Surveys from the draft to the dashboard (FR-AI-19…21, FR-AI-23, FR-AI-24).

    draft → published (groups and k are fixed) → people answer → ended → free texts are analysed and deleted → results

Submitting an answer is not audited and not logged: the participation record is all that is kept about who took part,
and it is deleted when the survey has ended (NFR-PRV-14).
"""

import json
from collections import Counter
from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.engagement import groups as gr
from app.ai.engagement import repository as repo
from app.ai.engagement import results, sentiment
from app.ai.engagement.models import Award, Nomination, Survey, SurveyAnswer, SurveyParticipation, SurveyQuestion, SurveyResponse
from app.ai.engagement.recognition import open_campaigns
from app.ai.engagement.schemas import (
    DepartmentEngagement,
    EngagementDashboard,
    MySurvey,
    QuestionOut,
    RecognitionFigures,
    ResponseIn,
    SurveyIn,
    SurveyOut,
    SurveyResults,
)
from app.ai.llm.gateway import LLMGateway
from app.ai.names import person_name
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import fold, utcnow
from app.errors import Conflict, NotFound, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus

SCALES = {"likert": range(1, 6), "enps": range(0, 11)}
TREND = 8             # surveys in the trend of the dashboard
BATCHES = 5           # calls to the model per request, so a request stays short


def _status(survey: Survey) -> str:
    if survey.published_at is None:
        return "draft"
    return "closed" if results.is_closed(survey) else "open"


def _get(db: Session, survey_id: int) -> Survey:
    survey = repo.get_survey(db, survey_id)
    if survey is None:
        raise NotFound("Survey not found")
    return survey


def _questions(survey: Survey) -> list[QuestionOut]:
    return [QuestionOut(id=q.id, kind=q.kind, text=q.text) for q in survey.questions]


def _out(survey: Survey, responses: dict[int, int], texts: dict[int, int]) -> SurveyOut:
    status = _status(survey)
    return SurveyOut(
        id=survey.id, title=survey.title, description=survey.description, status=status, ends_on=survey.ends_on,
        department_ids=json.loads(survey.audience), questions=_questions(survey), created_by_name=survey.created_by_name,
        published_at=survey.published_at, invited=None if status == "draft" else sum(results.invited(survey).values()),
        responses=None if status == "draft" else responses.get(survey.id, 0),
        texts_to_analyse=texts.get(survey.id, 0) if status == "closed" else 0)


# ---------- HR manages surveys (FR-AI-19) ----------

def list_surveys(db: Session) -> list[SurveyOut]:
    responses, texts = repo.response_counts(db), repo.count_texts(db)
    return [_out(s, responses, texts) for s in repo.surveys(db)]


def get_survey(db: Session, survey_id: int) -> SurveyOut:
    return _out(_get(db, survey_id), repo.response_counts(db), repo.count_texts(db))


def _apply(db: Session, survey: Survey, data: SurveyIn) -> None:
    if data.ends_on < date.today():
        raise ValidationFailed("The last day must not be in the past")
    for department_id in data.department_ids:
        organization.get_department(db, department_id)  # 404 for an unknown department
    survey.title, survey.description, survey.ends_on = data.title, data.description, data.ends_on
    survey.audience = json.dumps(sorted(set(data.department_ids)))
    survey.questions = [SurveyQuestion(position=i, kind=q.kind, text=q.text) for i, q in enumerate(data.questions)]


def create(db: Session, user, data: SurveyIn) -> SurveyOut:
    survey = Survey(created_by_name=person_name(db, user), groups="{}", invited="{}", lexicon_used=False)
    _apply(db, survey, data)
    repo.add(db, survey)
    audit.record(db, "survey.created", user, "survey", survey.id, survey.title)
    db.commit()
    return get_survey(db, survey.id)


def _draft(db: Session, survey_id: int) -> Survey:
    survey = _get(db, survey_id)
    if survey.published_at is not None:
        raise Conflict("A published survey cannot be changed")
    return survey


def change(db: Session, user, survey_id: int, data: SurveyIn) -> SurveyOut:
    survey = _draft(db, survey_id)
    _apply(db, survey, data)
    audit.record(db, "survey.updated", user, "survey", survey.id, survey.title)
    db.commit()
    return get_survey(db, survey.id)


def delete(db: Session, user, survey_id: int) -> None:
    survey = _draft(db, survey_id)
    audit.record(db, "survey.deleted", user, "survey", survey.id, survey.title)
    repo.remove(db, survey)
    db.commit()


def publish(db: Session, settings: Settings, user, survey_id: int) -> SurveyOut:
    """Opens the survey. The groups and the minimum number of responses are fixed from now on."""
    survey = _draft(db, survey_id)
    if survey.ends_on < date.today():
        raise Conflict("The last day is in the past: change it first")
    k = settings.ai.engagement.min_responses
    departments = organization.list_departments(db)
    chosen = json.loads(survey.audience)
    audience = gr.subtree(departments, chosen) if chosen else {d.id for d in departments}
    people = [p for p in results.active_people(db) if p.department_id in audience]
    if len(people) < k:
        raise ValidationFailed(f"An anonymous survey needs at least {k} people")
    groups = gr.build_groups(departments, audience, Counter(p.department_id for p in people), k)
    survey.min_responses, survey.published_at = k, utcnow()
    survey.groups = json.dumps(groups)
    survey.invited = json.dumps({str(g) if g else "": n for g, n in Counter(
        groups[p.department_id] for p in people).items()})
    audit.record(db, "survey.published", user, "survey", survey.id, f"{survey.title}: {len(people)} people")
    accounts = employees.directory(db, [p.id for p in people])
    bus.publish("survey.published", db=db, title=survey.title, ends_on=survey.ends_on,
                user_ids=sorted({a.user_id for a in accounts.values()}))
    db.commit()
    return get_survey(db, survey.id)


def close(db: Session, user, survey_id: int) -> SurveyOut:
    """Ends an open survey early."""
    survey = _get(db, survey_id)
    if _status(survey) != "open":
        raise Conflict("Only an open survey can be ended")
    survey.closed_at = utcnow()
    repo.delete_participations(db, [survey.id])
    audit.record(db, "survey.closed", user, "survey", survey.id, survey.title)
    db.commit()
    return get_survey(db, survey.id)


def forget_participants(db: Session) -> None:
    """Deletes who took part in surveys that have ended; runs when the application starts and after each analysis."""
    repo.delete_participations(db, [s.id for s in repo.surveys(db, published=True) if results.is_closed(s)])
    db.commit()


# ---------- People answer (FR-AI-20) ----------

def my_surveys(db: Session, user) -> list[MySurvey]:
    me = employees.viewer_record(db, user)
    if me is None or not me.is_active:
        return []
    answered = repo.answered(db, user.id)
    return [MySurvey(id=s.id, title=s.title, description=s.description, ends_on=s.ends_on, questions=_questions(s),
                     answered=s.id in answered, min_responses=s.min_responses)
            for s in repo.surveys(db, published=True)
            if _status(s) == "open" and me.department_id in results.group_map(s)]


def _answers(survey: Survey, data: ResponseIn) -> list[SurveyAnswer]:
    given = {a.question_id: a for a in data.answers}
    if len(given) != len(data.answers) or not set(given) <= {q.id for q in survey.questions}:
        raise ValidationFailed("The answers do not fit the questions of this survey")
    out = []
    for q in survey.questions:
        answer = given.get(q.id)
        if q.kind == "text":
            if answer and answer.value is not None:
                raise ValidationFailed(f"“{q.text}” is answered with a text")
            if answer and answer.text:
                out.append(SurveyAnswer(question_id=q.id, text=answer.text))
        elif answer is None or answer.text or answer.value not in SCALES[q.kind]:
            scale = SCALES[q.kind]
            raise ValidationFailed(f"Please answer “{q.text}” from {scale[0]} to {scale[-1]}")
        else:
            out.append(SurveyAnswer(question_id=q.id, value=answer.value))
    return out


def submit(db: Session, user, survey_id: int, data: ResponseIn) -> None:
    me = employees.get_own(db, user)
    survey = repo.get_survey(db, survey_id)
    groups = results.group_map(survey) if survey else {}
    if survey is None or survey.published_at is None or not me.is_active or me.department_id not in groups:
        raise NotFound("Survey not found")
    if _status(survey) != "open":
        raise Conflict("This survey has ended")
    answers = _answers(survey, data)
    same = {"created_at": survey.published_at, "updated_at": survey.published_at}  # rows say nothing about the time
    try:
        repo.add(db, SurveyParticipation(survey_id=survey.id, user_id=user.id, **same))
    except IntegrityError:
        db.rollback()
        raise Conflict("You have already answered this survey") from None
    response = repo.add(db, SurveyResponse(survey_id=survey.id, department_id=groups[me.department_id], **same))
    for answer in answers:
        answer.response_id, answer.created_at, answer.updated_at = response.id, survey.published_at, survey.published_at
    repo.add_all(db, answers)
    db.commit()


# ---------- Free texts (FR-AI-21) ----------

def analyse(db: Session, settings: Settings, llm: LLMGateway, user, survey_id: int) -> SurveyOut:
    """Classifies the next free texts of an ended survey and deletes them. Long surveys need several calls:
    ``texts_to_analyse`` says how many are left."""
    survey = _get(db, survey_id)
    if _status(survey) != "closed":
        raise Conflict("The answers are analysed after the survey has ended")
    forget_participants(db)
    if repo.response_counts(db).get(survey.id, 0) < survey.min_responses:
        repo.delete_texts(db, survey.id)  # nothing will ever be shown, so nothing is sent or kept
        db.commit()
        return get_survey(db, survey.id)
    names: set[str] = set()
    for _ in range(BATCHES):
        batch = repo.texts(db, survey.id, settings.ai.engagement.analysis_batch)
        if not batch:
            break
        names = names or _names(db)
        db.commit()  # gives the database connection back while the model reads
        tags, by_words = sentiment.classify(db, llm, user, [text for _id, text in batch], names)
        for (answer_id, _text), tag in zip(batch, tags, strict=True):
            repo.save_analysis(db, answer_id, tag.sentiment, ",".join(tag.topics))
        survey.lexicon_used = survey.lexicon_used or by_words
        audit.record(db, "survey.analysed", user, "survey", survey.id, f"{len(batch)} texts")
        db.commit()
    return get_survey(db, survey.id)


def _names(db: Session) -> set[str]:
    """First and last names of everyone employed today, to hide them in free texts."""
    people = employees.directory(db, [p.id for p in results.active_people(db)])
    return {fold(part) for p in people.values() for part in p.full_name.split() if len(part) > 1}


# ---------- Results and dashboard (FR-AI-23) ----------

def survey_results(db: Session, user, survey_id: int) -> SurveyResults:
    scope = results.scope_of(db, user)
    survey = _get(db, survey_id)
    if _status(survey) != "closed":
        raise Conflict("There are no results before the survey has ended")
    return results.results(db, survey, scope)


def dashboard(db: Session, user) -> EngagementDashboard:
    scope = results.scope_of(db, user)
    ended = sorted((s for s in repo.surveys(db, published=True) if results.is_closed(s)),
                   key=lambda s: (results.ended_on(s), s.id))
    trend = results.trend(db, ended[-TREND:], scope)
    latest = next((s for s in reversed(ended) if trend and s.id == trend[-1].survey_id), None)
    year = utcnow() - timedelta(days=365)
    return EngagementDashboard(
        scope=scope.label, trend=trend, latest=results.results(db, latest, scope) if latest else None,
        recognition=RecognitionFigures(open_campaigns=open_campaigns(db), nominations=repo.count_since(db, Nomination, year),
                                       awards=repo.count_since(db, Award, year)))


# ---------- For other modules (FR-AI-24) ----------

def engagement_by_department(db: Session, period: tuple[date, date]) -> list[DepartmentEngagement]:
    """Engagement per department from the surveys that ended in ``period`` (first and last day included). Read-only.
    Departments that are too small are left out; the minimum is the one the participants were promised."""
    first, last = period
    return results.by_department(db, [s for s in repo.surveys(db, published=True)
                                      if results.is_closed(s) and first <= results.ended_on(s) <= last])
