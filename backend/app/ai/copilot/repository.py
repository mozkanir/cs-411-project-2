from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.ai.copilot.models import (
    OPEN_ACTIONS,
    ActionDraft,
    ActionStatus,
    Conversation,
    Message,
    PolicyChunk,
    PolicyDocument,
)


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


# ---------- Policies ----------

def policies(db: Session, include_inactive: bool) -> list[PolicyDocument]:
    stmt = select(PolicyDocument)
    if not include_inactive:
        stmt = stmt.where(PolicyDocument.is_active)
    return list(db.scalars(stmt.order_by(PolicyDocument.category, PolicyDocument.title)))


def get_policy(db: Session, policy_id: int) -> PolicyDocument | None:
    return db.get(PolicyDocument, policy_id)


def policy_by_title(db: Session, title: str) -> PolicyDocument | None:
    return db.scalar(select(PolicyDocument).where(func.fold(PolicyDocument.title) == func.fold(title)))


def delete_policy(db: Session, policy: PolicyDocument) -> None:
    db.delete(policy)


def policy_revision(db: Session) -> tuple:
    """Changes whenever a document is added, changed or deleted: the index is built again then."""
    return tuple(db.execute(select(func.count(), func.sum(PolicyDocument.id), func.max(PolicyDocument.updated_at))
                            .select_from(PolicyDocument)).one())


def active_chunks(db: Session) -> list[PolicyChunk]:
    return list(db.scalars(select(PolicyChunk).join(PolicyDocument).where(PolicyDocument.is_active)
                           .options(selectinload(PolicyChunk.document))
                           .order_by(PolicyChunk.document_id, PolicyChunk.position)))


# ---------- Conversations ----------

def conversations(db: Session, user_id: int, limit: int = 50) -> list[Conversation]:
    return list(db.scalars(select(Conversation).where(Conversation.user_id == user_id)
                           .order_by(Conversation.last_message_at.desc(), Conversation.id.desc()).limit(limit)))


def get_conversation(db: Session, user_id: int, conversation_id: int) -> Conversation | None:
    return db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id))


def messages(db: Session, conversation_id: int) -> list[Message]:
    return list(db.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)))


def last_questions(db: Session, conversation_id: int, count: int) -> list[str]:
    rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id, Message.from_user)
                      .order_by(Message.id.desc()).limit(count))
    return [m.content for m in rows][::-1]


def delete_conversations(db: Session, user_id: int | None = None, conversation_id: int | None = None,
                         before: datetime | None = None) -> int:
    """Delete the matching conversations with their messages and actions."""
    ids = select(Conversation.id)
    if user_id is not None:
        ids = ids.where(Conversation.user_id == user_id)
    if conversation_id is not None:
        ids = ids.where(Conversation.id == conversation_id)
    if before is not None:
        ids = ids.where(Conversation.last_message_at < before)
    found = list(db.scalars(ids))
    if found:
        for model, column in ((Message, Message.conversation_id), (ActionDraft, ActionDraft.conversation_id),
                              (Conversation, Conversation.id)):
            db.execute(delete(model).where(column.in_(found)))
    return len(found)


# ---------- Pending actions ----------

def get_action(db: Session, user_id: int, action_id: int) -> ActionDraft | None:
    return db.scalar(select(ActionDraft).where(ActionDraft.id == action_id, ActionDraft.user_id == user_id))


def actions(db: Session, conversation_id: int) -> dict[int, ActionDraft]:
    return {a.id: a for a in db.scalars(select(ActionDraft).where(ActionDraft.conversation_id == conversation_id))}


def open_action(db: Session, user_id: int, conversation_id: int, now: datetime) -> ActionDraft | None:
    return db.scalar(select(ActionDraft).where(
        ActionDraft.user_id == user_id, ActionDraft.conversation_id == conversation_id,
        ActionDraft.status.in_(OPEN_ACTIONS), ActionDraft.expires_at > now))


def replace_open_actions(db: Session, user_id: int) -> None:
    db.execute(update(ActionDraft).where(ActionDraft.user_id == user_id, ActionDraft.status.in_(OPEN_ACTIONS))
               .values(status=ActionStatus.REPLACED).execution_options(synchronize_session=False))


def claim(db: Session, action_id: int, now: datetime) -> bool:
    """Mark a pending action as executed; only one request can win (single use)."""
    result = db.execute(update(ActionDraft).where(
        ActionDraft.id == action_id, ActionDraft.status == ActionStatus.PENDING, ActionDraft.expires_at > now,
    ).values(status=ActionStatus.EXECUTED).execution_options(synchronize_session=False))
    return result.rowcount == 1
