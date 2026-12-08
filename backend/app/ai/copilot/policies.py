"""Policy documents managed by HR (FR-AI-02): saved, split into passages and found by the Copilot."""

from pathlib import PurePath

from sqlalchemy.orm import Session

from app.ai.copilot import repository as repo
from app.ai.copilot.models import PolicyChunk, PolicyDocument
from app.ai.copilot.retrieval import split
from app.ai.copilot.schemas import PolicyIn
from app.ai.textfiles import extract_text
from app.config import Settings
from app.errors import Conflict, NotFound, ValidationFailed
from app.platform.audit import service as audit
from app.platform.roles import Role


def list_policies(db: Session, user) -> list[PolicyDocument]:
    """HR also sees documents that are switched off."""
    return repo.policies(db, include_inactive=user.has_any_role(Role.HR))


def get(db: Session, user, policy_id: int) -> PolicyDocument:
    policy = repo.get_policy(db, policy_id)
    if policy is None or not (policy.is_active or user.has_any_role(Role.HR)):
        raise NotFound("Policy not found")
    return policy


def _apply(db: Session, settings: Settings, actor, policy: PolicyDocument, data: PolicyIn) -> None:
    same = repo.policy_by_title(db, data.title)
    if same is not None and same.id != policy.id:
        raise Conflict(f"There is already a policy called '{same.title}'")
    passages = split(data.content, settings.ai.copilot.passage_chars)
    if not passages:
        raise ValidationFailed("The document has headings but no text")
    policy.title, policy.category = data.title, data.category
    policy.content, policy.is_active = data.content, data.is_active
    policy.updated_by_name = actor.full_name if actor else "System"
    policy.chunks = [PolicyChunk(position=i, heading=heading, text=text)
                     for i, (heading, text) in enumerate(passages)]


def create(db: Session, settings: Settings, actor, data: PolicyIn) -> PolicyDocument:
    policy = PolicyDocument()
    _apply(db, settings, actor, policy, data)
    repo.add(db, policy)
    audit.record(db, "policy.created", actor, "policy", policy.id, policy.title)
    db.commit()
    return policy


def upload(db: Session, settings: Settings, actor, title: str | None, category: str, filename: str,
           content: bytes) -> PolicyDocument:
    """A document from a file. Only its text is kept, so there is no file to store or to serve."""
    if len(content) > settings.app.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"The file is larger than {settings.app.max_upload_mb} MB")
    text = extract_text(filename, content)
    title = (title or "").strip() or PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
    category = category.strip()
    if not 3 <= len(title) <= 150 or not 2 <= len(category) <= 60 or len(text) < 20:
        raise ValidationFailed("The document needs a title (3–150 characters), a category and at least a sentence")
    return create(db, settings, actor, PolicyIn(title=title, category=category, content=text))


def update(db: Session, settings: Settings, actor, policy_id: int, data: PolicyIn) -> PolicyDocument:
    policy = get(db, actor, policy_id)
    _apply(db, settings, actor, policy, data)
    audit.record(db, "policy.updated", actor, "policy", policy.id, policy.title)
    db.commit()
    return policy


def delete(db: Session, actor, policy_id: int) -> None:
    policy = get(db, actor, policy_id)
    audit.record(db, "policy.deleted", actor, "policy", policy.id, policy.title)
    repo.delete_policy(db, policy)
    db.commit()
