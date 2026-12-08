"""Database access of surveys and recognition programs.

Responses are only ever read as counts per group. There is no query that returns the answers of one response, and the
free texts are read by the analysis alone, without their response or group.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.ai.engagement.models import (
    Award,
    Campaign,
    Nomination,
    Survey,
    SurveyAnswer,
    SurveyParticipation,
    SurveyQuestion,
    SurveyResponse,
)


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def add_all(db: Session, entities) -> None:
    db.add_all(entities)
    db.flush()


def remove(db: Session, entity) -> None:
    db.delete(entity)


# ---------- Surveys ----------

def get_survey(db: Session, survey_id: int) -> Survey | None:
    return db.get(Survey, survey_id)


def surveys(db: Session, published: bool = False) -> list[Survey]:
    stmt = select(Survey).order_by(Survey.id.desc())
    return list(db.scalars(stmt.where(Survey.published_at.is_not(None)) if published else stmt))


def response_counts(db: Session) -> dict[int, int]:
    return dict(db.execute(select(SurveyResponse.survey_id, func.count()).group_by(SurveyResponse.survey_id)).all())


def answered(db: Session, user_id: int) -> set[int]:
    return set(db.scalars(select(SurveyParticipation.survey_id).where(SurveyParticipation.user_id == user_id)))


def delete_participations(db: Session, survey_ids: list[int]) -> None:
    if survey_ids:
        db.execute(delete(SurveyParticipation).where(SurveyParticipation.survey_id.in_(survey_ids))
                   .execution_options(synchronize_session=False))


# ---------- Free texts ----------

def _texts(survey_id: int):
    return (SurveyAnswer.text.is_not(None),
            SurveyAnswer.question_id.in_(select(SurveyQuestion.id).where(SurveyQuestion.survey_id == survey_id)))


def count_texts(db: Session) -> dict[int, int]:
    """{survey: texts that have not been analysed}"""
    return dict(db.execute(select(SurveyQuestion.survey_id, func.count())
                           .join(SurveyAnswer, SurveyAnswer.question_id == SurveyQuestion.id)
                           .where(SurveyAnswer.text.is_not(None)).group_by(SurveyQuestion.survey_id)).all())


def texts(db: Session, survey_id: int, limit: int) -> list[tuple[int, str]]:
    """(answer id, text) in the order of the random ids."""
    return [tuple(row) for row in db.execute(
        select(SurveyAnswer.id, SurveyAnswer.text).where(*_texts(survey_id)).order_by(SurveyAnswer.id).limit(limit))]


def save_analysis(db: Session, answer_id: int, sentiment: str, topics: str) -> None:
    """Keeps the classification and deletes the text."""
    db.execute(update(SurveyAnswer).where(SurveyAnswer.id == answer_id, SurveyAnswer.text.is_not(None))
               .values(sentiment=sentiment, topics=topics, text=None).execution_options(synchronize_session=False))


def delete_texts(db: Session, survey_id: int) -> None:
    db.execute(update(SurveyAnswer).where(*_texts(survey_id)).values(text=None)
               .execution_options(synchronize_session=False))


# ---------- Aggregates ----------

@dataclass
class Tally:
    """Counts of one group, or of several groups added together."""

    responses: int = 0
    values: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))  # {question: {value: answers}}
    sentiments: Counter = field(default_factory=Counter)
    topics: Counter = field(default_factory=Counter)

    def include(self, other: "Tally") -> None:
        self.responses += other.responses
        for question_id, counts in other.values.items():
            self.values[question_id] += counts
        self.sentiments += other.sentiments
        self.topics += other.topics


def tallies(db: Session, survey_id: int) -> dict[int | None, Tally]:
    """{group: counts}"""
    out: dict[int | None, Tally] = defaultdict(Tally)
    group = SurveyResponse.department_id
    for department_id, n in db.execute(select(group, func.count()).where(SurveyResponse.survey_id == survey_id)
                                       .group_by(group)):
        out[department_id].responses = n
    answers = (SurveyAnswer.response_id == SurveyResponse.id,)
    for department_id, question_id, value, n in db.execute(
            select(group, SurveyAnswer.question_id, SurveyAnswer.value, func.count()).join(SurveyAnswer, *answers)
            .where(SurveyResponse.survey_id == survey_id, SurveyAnswer.value.is_not(None))
            .group_by(group, SurveyAnswer.question_id, SurveyAnswer.value)):
        out[department_id].values[question_id][value] += n
    for department_id, sentiment, topics, n in db.execute(
            select(group, SurveyAnswer.sentiment, SurveyAnswer.topics, func.count()).join(SurveyAnswer, *answers)
            .where(SurveyResponse.survey_id == survey_id, SurveyAnswer.sentiment.is_not(None))
            .group_by(group, SurveyAnswer.sentiment, SurveyAnswer.topics)):
        out[department_id].sentiments[sentiment] += n
        for topic in filter(None, (topics or "").split(",")):
            out[department_id].topics[topic] += n
    return out


# ---------- Recognition programs ----------

def get_campaign(db: Session, campaign_id: int) -> Campaign | None:
    return db.get(Campaign, campaign_id)


def campaigns(db: Session) -> list[Campaign]:
    return list(db.scalars(select(Campaign).order_by(Campaign.ends_on.desc(), Campaign.id.desc())))


def nominations(db: Session, campaign_id: int | None = None, nominator_id: int | None = None) -> list[Nomination]:
    stmt = select(Nomination).order_by(Nomination.id)
    if campaign_id is not None:
        stmt = stmt.where(Nomination.campaign_id == campaign_id)
    if nominator_id is not None:
        stmt = stmt.where(Nomination.nominator_id == nominator_id)
    return list(db.scalars(stmt))


def count_since(db: Session, model, moment: datetime) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.created_at >= moment))


def awards(db: Session, limit: int) -> list[tuple[Award, Campaign]]:
    return [tuple(row) for row in db.execute(
        select(Award, Campaign).join(Campaign, Award.campaign_id == Campaign.id)
        .order_by(Campaign.announced_at.desc(), Award.category, Award.id).limit(limit))]


def announce(db: Session, campaign_id: int, moment: datetime) -> bool:
    """Marks a campaign as announced, once."""
    return db.execute(update(Campaign).where(Campaign.id == campaign_id, Campaign.announced_at.is_(None))
                      .values(announced_at=moment).execution_options(synchronize_session=False)).rowcount == 1
