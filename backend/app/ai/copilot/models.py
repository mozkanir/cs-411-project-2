"""Policies, conversations and pending actions of the HR Copilot (FR-AI-01…06).

Everything a user writes, every answer and every proposed action is stored encrypted (NFR-PRV-15).
Policy documents are not personal data and stay readable, so they can be indexed.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.platform.privacy import EncryptedString


class PolicyDocument(Base):
    __tablename__ = "ai_policy_documents"

    title: Mapped[str] = mapped_column(String(150), unique=True)
    category: Mapped[str] = mapped_column(String(60))
    content: Mapped[str] = mapped_column(Text)  # Markdown or plain text
    is_active: Mapped[bool] = mapped_column(default=True)  # only active documents are used for answers
    updated_by_name: Mapped[str] = mapped_column(String(200))

    chunks: Mapped[list["PolicyChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="PolicyChunk.position")


class PolicyChunk(Base):
    """A short passage of a document: what the retriever finds and what an answer cites."""

    __tablename__ = "ai_policy_chunks"

    document_id: Mapped[int] = mapped_column(ForeignKey("ai_policy_documents.id"), index=True)
    position: Mapped[int]
    heading: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[PolicyDocument] = relationship(back_populates="chunks")


class Conversation(Base):
    __tablename__ = "ai_conversations"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(EncryptedString)  # the beginning of the first question
    last_message_at: Mapped[datetime] = mapped_column(index=True)


class ActionStatus(StrEnum):
    CHOOSING = "choosing"    # a name or request is ambiguous: the user has to choose first
    PENDING = "pending"      # waits for Confirm or Cancel
    BLOCKED = "blocked"      # a precondition fails: the card shows why, Confirm is refused
    EXECUTED = "executed"
    FAILED = "failed"        # confirmed, but the responsible module refused
    CANCELLED = "cancelled"
    REPLACED = "replaced"    # a newer proposal took its place
    EXPIRED = "expired"      # derived from expires_at when it is read


OPEN_ACTIONS = (ActionStatus.CHOOSING, ActionStatus.PENDING, ActionStatus.BLOCKED)


class ActionDraft(Base):
    """A state-changing action the Copilot proposed and a person has to confirm (FR-AI-05, AD-30)."""

    __tablename__ = "ai_action_drafts"
    __table_args__ = (  # the database guarantees at most one open action per user
        Index("uq_ai_open_action", "user_id", unique=True,
              sqlite_where=text("status IN ('choosing', 'pending', 'blocked')"),
              postgresql_where=text("status IN ('choosing', 'pending', 'blocked')")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("ai_conversations.id"), index=True)
    tool: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[str] = mapped_column(EncryptedString)  # validated arguments as JSON: exactly what Confirm runs
    card: Mapped[str] = mapped_column(EncryptedString)       # the confirmation card as it was shown, as JSON
    status: Mapped[str] = mapped_column(String(20))
    expires_at: Mapped[datetime]


class Message(Base):
    __tablename__ = "ai_messages"

    conversation_id: Mapped[int] = mapped_column(ForeignKey("ai_conversations.id"), index=True)
    from_user: Mapped[bool]
    content: Mapped[str] = mapped_column(EncryptedString)  # the question, or the answer as JSON
    action_id: Mapped[int | None] = mapped_column(ForeignKey("ai_action_drafts.id"))
