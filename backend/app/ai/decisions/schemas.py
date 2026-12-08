from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.ai.decisions.models import ContextType, RecommendationStatus


class Factor(BaseModel):
    """One existing signal, as the module that owns it calculated it."""

    label: str
    value: str
    effect: Literal["for", "against", "info"] = "info"


# ---------- The explanation (FR-AI-16) ----------

class Point(BaseModel):
    option: int
    text: str = Field(min_length=1, max_length=500)


class Explanation(BaseModel):
    """The JSON a language model or the template returns; people are "Person A", "Person B", …"""

    summary: str = Field(min_length=1, max_length=900)
    points: list[Point] = Field(max_length=20)


# ---------- What can be asked ----------

class Subject(BaseModel):
    id: int
    label: str


class ContextOut(BaseModel):
    context: ContextType
    label: str
    question: str
    needs_subject: bool
    search_people: bool = Field(description="Any employee can be chosen: use the employee search")
    subjects: list[Subject]


class RecommendationIn(BaseModel):
    context: ContextType
    subject_id: int | None = Field(default=None, description="Posting, position, employee or department; "
                                                             "None: the manager's own team (allocation)")


# ---------- Memo ----------

class NextStep(BaseModel):
    """Where the decision is carried out. Deciding changes nothing by itself."""

    label: str
    href: str


Risk = Literal["low", "medium", "high"]


class OptionOut(BaseModel):
    rank: int
    kind: str
    title: str
    detail: str | None = Field(description="Current job of a colleague")
    factors: list[Factor]
    explanation: str
    risk: Risk | None = Field(None, description="Attrition risk level today; HR and the direct manager only, never stored")


class RecommendationOut(BaseModel):
    id: int
    context: ContextType
    context_label: str
    title: str
    status: RecommendationStatus
    created_by_name: str
    created_at: datetime
    decided_by_name: str | None
    decided_at: datetime | None


class RecommendationDetail(RecommendationOut):
    facts: list[Factor]
    risk: Risk | None = Field(None, description="Of the person the memo is about (development)")
    ranking: str
    summary: str
    offline: bool
    options: list[OptionOut]
    chosen_rank: int | None
    reason: str | None
    next_step: NextStep | None


class DecisionIn(BaseModel):
    decision: Literal["accepted", "overridden", "rejected"]
    option: int | None = Field(default=None, description="Overridden: the rank of the option chosen instead, if any")
    reason: str | None = Field(default=None, max_length=2000, description="Required unless accepted")

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


# ---------- Oversight (FR-AI-18) ----------

class OversightRow(BaseModel):
    context: ContextType | None = Field(description="None: all together")
    label: str
    total: int
    pending: int
    accepted: int
    overridden: int
    rejected: int
    acceptance_rate: float | None = Field(description="Accepted ÷ decided, percent")
    average_days: float | None = Field(description="From the memo to the decision")


class OversightReport(BaseModel):
    months: int
    rows: list[OversightRow]
    total: OversightRow
    written_by_model: int = Field(description="Memos explained by a language model; the others used the template")
