"""Surveys, anonymous responses and recognition programs (FR-AI-19…24).

Anonymity is a property of this data model (AD-33), not of a permission check: a response has no user and no time, only
a group of departments with at least k people. ``SurveyParticipation`` says who has answered, to prevent a second
answer, and has nothing in common with a response: response ids are random, all timestamps of a survey are equal, and
participations are deleted when the survey has ended.
"""

import secrets
from datetime import date, datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.platform.privacy import EncryptedString


def random_id() -> int:
    """An id that says nothing about when a row was added."""
    return secrets.randbelow(2**52) + 1


class Survey(Base):
    __tablename__ = "ai_surveys"
    __table_args__ = {"sqlite_autoincrement": True}  # ids of deleted rows are not used again

    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(Text, default="[]")  # department ids as JSON; sub-departments are included
    ends_on: Mapped[date]
    created_by_name: Mapped[str] = mapped_column(String(200))
    # Fixed when the survey is published, so the promise to the participants cannot change later:
    min_responses: Mapped[int | None]                    # k: results of smaller groups are never shown
    groups: Mapped[str] = mapped_column(Text, default="{}")   # {department id: group id or null} as JSON
    invited: Mapped[str] = mapped_column(Text, default="{}")  # {group id or "": people} as JSON
    published_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]                   # ended by HR before ``ends_on``
    lexicon_used: Mapped[bool] = mapped_column(default=False)  # some texts were analysed without a language model

    questions: Mapped[list["SurveyQuestion"]] = relationship(
        order_by="SurveyQuestion.position", cascade="all, delete-orphan", lazy="selectin")


class SurveyQuestion(Base):
    __tablename__ = "ai_survey_questions"

    survey_id: Mapped[int] = mapped_column(ForeignKey("ai_surveys.id"), index=True)
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(10))  # likert (1–5), enps (0–10), text
    text: Mapped[str] = mapped_column(String(300))


class SurveyParticipation(Base):
    """Who has answered. Not linked to the response."""

    __tablename__ = "ai_survey_participations"
    __table_args__ = (UniqueConstraint("survey_id", "user_id"),)

    survey_id: Mapped[int] = mapped_column(ForeignKey("ai_surveys.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)


class SurveyResponse(Base):
    __tablename__ = "ai_survey_responses"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=random_id)
    survey_id: Mapped[int] = mapped_column(ForeignKey("ai_surveys.id"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))  # the group, not always the own one


class SurveyAnswer(Base):
    __tablename__ = "ai_survey_answers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=random_id)
    response_id: Mapped[int] = mapped_column(ForeignKey("ai_survey_responses.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("ai_survey_questions.id"), index=True)
    value: Mapped[int | None]
    text: Mapped[str | None] = mapped_column(EncryptedString)  # deleted as soon as it has been analysed
    sentiment: Mapped[str | None] = mapped_column(String(10))
    topics: Mapped[str | None] = mapped_column(String(200))    # comma separated, from a fixed list


# ---------- Recognition programs (FR-AI-22) ----------

class Campaign(Base):
    __tablename__ = "ai_campaigns"
    __table_args__ = {"sqlite_autoincrement": True}  # ids of deleted rows are not used again

    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    categories: Mapped[str] = mapped_column(Text)  # JSON list
    starts_on: Mapped[date]
    ends_on: Mapped[date]
    created_by_name: Mapped[str] = mapped_column(String(200))
    announced_at: Mapped[datetime | None]


class Nomination(Base):
    __tablename__ = "ai_nominations"
    __table_args__ = (UniqueConstraint("campaign_id", "category", "nominator_id"),)

    campaign_id: Mapped[int] = mapped_column(ForeignKey("ai_campaigns.id"), index=True)
    category: Mapped[str] = mapped_column(String(80))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    nominator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    nominator_name: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(EncryptedString)


class Award(Base):
    __tablename__ = "ai_awards"
    __table_args__ = (UniqueConstraint("campaign_id", "category", "employee_id"),)

    campaign_id: Mapped[int] = mapped_column(ForeignKey("ai_campaigns.id"), index=True)
    category: Mapped[str] = mapped_column(String(80))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    citation: Mapped[str | None] = mapped_column(String(500))  # written by HR for the wall
