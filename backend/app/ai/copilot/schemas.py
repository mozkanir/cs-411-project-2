from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.copilot.models import ActionStatus


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Policies (FR-AI-02) ----------

class PolicyIn(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    category: str = Field(default="General", min_length=2, max_length=60)
    content: str = Field(min_length=20, max_length=200_000, description="Markdown or plain text")
    is_active: bool = True

    _strip = field_validator("title", "category", "content", mode="before")(_strip)


class PolicySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    category: str
    is_active: bool
    updated_at: datetime
    updated_by_name: str


class PolicyOut(PolicySummary):
    content: str


# ---------- Answers (FR-AI-01, FR-AI-03, FR-AI-04) ----------

class Link(BaseModel):
    label: str
    href: str


class Fact(BaseModel):
    """One line of a result, e.g. "Annual Leave – 9 days available"."""

    label: str
    value: str
    detail: str | None = None


class Source(BaseModel):
    number: int  # the [n] in the answer
    document_id: int
    title: str
    heading: str
    excerpt: str


class Answer(BaseModel):
    """What the Copilot says. ``text`` is written by the model only when ``kind`` is "policy"."""

    kind: Literal["policy", "data", "help", "question", "unknown", "refused", "action"]
    text: str
    facts: list[Fact] = []
    link: Link | None = None
    sources: list[Source] = []
    offline: bool = False


# ---------- Confirmation cards (FR-AI-05) ----------

class Choice(BaseModel):
    id: int
    label: str
    detail: str


class CardPerson(BaseModel):
    name: str
    detail: str  # roles of the requester; department of the target
    employee_no: str | None = None


class CardContent(BaseModel):
    """Built by code from database records, never from text of the language model (AD-30)."""

    tool: str
    label: str
    risk: Literal["low", "medium", "high"]
    requester: CardPerson
    target: CardPerson | None = None
    parameters: list[Fact] = []
    consequences: list[str] = []
    needs_reason: bool = False
    needs_name: bool = False  # the target's full name must be typed
    problem: str | None = None
    choice_field: str | None = None
    choices: list[Choice] = []
    result: str | None = None
    link: Link | None = None


class ActionCard(CardContent):
    id: int
    status: ActionStatus
    expires_at: datetime


class Confirmation(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    typed_name: str | None = Field(default=None, max_length=200)

    _strip = field_validator("reason", "typed_name", mode="before")(_strip)


class ChoiceIn(BaseModel):
    option_id: int


# ---------- Conversations (FR-AI-06) ----------

class Question(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: int | None = None

    _strip = field_validator("message", mode="before")(_strip)


class MessageOut(BaseModel):
    id: int
    from_user: bool
    created_at: datetime
    text: str
    answer: Answer | None = None
    action: ActionCard | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    last_message_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class Reply(BaseModel):
    conversation_id: int
    question: MessageOut
    answer: MessageOut


class CopilotStatus(BaseModel):
    offline: bool
    provider: str
    model: str | None
    suggestions: list[str]
