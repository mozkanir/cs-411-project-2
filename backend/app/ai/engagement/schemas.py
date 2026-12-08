from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True)]
QuestionKind = Literal["likert", "enps", "text"]
SurveyStatus = Literal["draft", "open", "closed"]


def _empty_to_none(value):
    return (value.strip() or None) if isinstance(value, str) else value


# ---------- Surveys (FR-AI-19) ----------

class QuestionIn(BaseModel):
    kind: QuestionKind
    text: Annotated[Text, Field(min_length=3, max_length=300)]


class SurveyIn(BaseModel):
    title: Annotated[Text, Field(min_length=3, max_length=150)]
    description: str | None = Field(default=None, max_length=2000)
    department_ids: list[int] = Field(default_factory=list, max_length=200,
                                      description="Empty: everyone. Sub-departments are included")
    ends_on: date = Field(description="The last day on which people can answer")
    questions: list[QuestionIn] = Field(min_length=1, max_length=20)

    _none = field_validator("description", mode="before")(_empty_to_none)

    @field_validator("questions")
    @classmethod
    def _questions(cls, questions):
        if sum(q.kind == "enps" for q in questions) > 1:
            raise ValueError("a survey has at most one eNPS question")
        if all(q.kind == "text" for q in questions):
            raise ValueError("a survey needs at least one question with a scale")
        return questions


class QuestionOut(BaseModel):
    id: int
    kind: QuestionKind
    text: str


class SurveyOut(BaseModel):
    id: int
    title: str
    description: str | None
    status: SurveyStatus
    ends_on: date
    department_ids: list[int]
    questions: list[QuestionOut]
    created_by_name: str
    published_at: datetime | None
    invited: int | None
    responses: int | None = Field(description="How many people have answered in all")
    texts_to_analyse: int = Field(description="Free-text answers of an ended survey that wait for the analysis")


class MySurvey(BaseModel):
    id: int
    title: str
    description: str | None
    ends_on: date
    questions: list[QuestionOut]
    answered: bool
    min_responses: int


class AnswerIn(BaseModel):
    question_id: int
    value: int | None = None
    text: str | None = Field(default=None, max_length=2000)

    _none = field_validator("text", mode="before")(_empty_to_none)


class ResponseIn(BaseModel):
    answers: list[AnswerIn] = Field(max_length=20)


# ---------- Results (FR-AI-21, FR-AI-23) ----------

class TopicCount(BaseModel):
    topic: str
    count: int


class QuestionResult(BaseModel):
    question_id: int
    kind: QuestionKind
    text: str
    average: float | None
    distribution: dict[int, int] | None = Field(None, description="Answers per value; only for the whole scope")


class GroupResult(BaseModel):
    """The aggregate of one group. Everything but the name is None when the group is hidden (NFR-PRV-14)."""

    department_id: int | None
    name: str
    invited: int | None
    responses: int | None
    participation: float | None
    score: float | None = Field(description="Average of the 1–5 questions on a scale from 0 to 100")
    enps: int | None = Field(description="Promoters (9–10) minus detractors (0–6), in points")
    positive: float | None = Field(description="Share of the free texts, percent")
    neutral: float | None
    negative: float | None
    topics: list[TopicCount] = Field(description="Topics mentioned by at least k people")
    questions: list[QuestionResult]
    suppressed: bool


class SurveyResults(BaseModel):
    survey_id: int
    title: str
    ended_on: date
    min_responses: int
    scope: str
    total: GroupResult
    departments: list[GroupResult]
    texts_to_analyse: int
    lexicon_used: bool


class TrendPoint(BaseModel):
    survey_id: int
    title: str
    ended_on: date
    score: float | None
    enps: int | None
    participation: float | None
    positive: float | None
    negative: float | None
    suppressed: bool


class RecognitionFigures(BaseModel):
    open_campaigns: int
    nominations: int = Field(description="Of the last 12 months, in the whole company")
    awards: int


class EngagementDashboard(BaseModel):
    scope: str
    trend: list[TrendPoint] = Field(description="Ended surveys, oldest first")
    latest: SurveyResults | None
    recognition: RecognitionFigures


class DepartmentEngagement(BaseModel):
    """For other modules (FR-AI-24): aggregates of the ended surveys of a period."""

    department_id: int
    department_name: str
    surveys: int
    responses: int
    score: float | None
    enps: int | None
    positive: float | None
    negative: float | None


# ---------- Recognition programs (FR-AI-22) ----------

CampaignStatus = Literal["planned", "open", "selection", "announced"]
Category = Annotated[Text, Field(min_length=2, max_length=80)]


class CampaignIn(BaseModel):
    title: Annotated[Text, Field(min_length=3, max_length=150)]
    description: str | None = Field(default=None, max_length=2000)
    categories: list[Category] = Field(min_length=1, max_length=8)
    starts_on: date
    ends_on: date

    _none = field_validator("description", mode="before")(_empty_to_none)

    @model_validator(mode="after")
    def _check(self):
        if self.ends_on < self.starts_on:
            raise ValueError("the last day must not be before the first day")
        if len({c.casefold() for c in self.categories}) != len(self.categories):
            raise ValueError("the categories must be different")
        return self


class CampaignOut(BaseModel):
    id: int
    title: str
    description: str | None
    categories: list[str]
    starts_on: date
    ends_on: date
    status: CampaignStatus
    my_categories: list[str] = Field(description="Categories in which the user has already nominated someone")


class NominationIn(BaseModel):
    category: str
    employee_id: int
    reason: Annotated[Text, Field(min_length=10, max_length=1000)]


class NominationOut(BaseModel):
    id: int
    category: str
    employee_name: str
    nominator_name: str
    reason: str
    created_at: datetime


class Nominee(BaseModel):
    category: str
    employee_id: int
    full_name: str
    position_title: str
    department_name: str
    recognition_notes: int = Field(description="Recognition the person received in continuous feedback (FR-TAL-12)")
    nominations: list[NominationOut]


class Winner(BaseModel):
    category: str
    employee_id: int
    citation: str | None = Field(default=None, max_length=500, description="Shown to everyone on the wall")

    _none = field_validator("citation", mode="before")(_empty_to_none)


class Announcement(BaseModel):
    winners: list[Winner] = Field(min_length=1, max_length=50)


class WallEntry(BaseModel):
    campaign_title: str
    category: str
    full_name: str
    position_title: str
    department_name: str
    citation: str | None
    announced_at: datetime
