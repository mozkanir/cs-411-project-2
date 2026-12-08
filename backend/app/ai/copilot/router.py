"""HR Copilot and policy API (FR-AI-01…07).

The Copilot is for everyone inside the company; candidates have no access. Conversations and proposed actions
belong to one user: for anybody else, administrators included, they do not exist. Policies are read by everyone
inside the company and managed by HR.
"""

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.orm import Session

from app.ai.copilot import actions, policies, service
from app.ai.copilot.retrieval import PolicyIndex
from app.ai.copilot.schemas import (
    ActionCard,
    ChoiceIn,
    Confirmation,
    ConversationDetail,
    ConversationOut,
    CopilotStatus,
    PolicyIn,
    PolicyOut,
    PolicySummary,
    Question,
    Reply,
)
from app.ai.copilot.tools import Context
from app.ai.llm.dependencies import get_llm
from app.ai.llm.gateway import LLMGateway
from app.config import Settings, get_app_settings
from app.database import get_db
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/copilot", tags=["copilot"])
policy_router = APIRouter(prefix="/api/policies", tags=["policies"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)


def get_policy_index(request: Request) -> PolicyIndex:
    return request.app.state.policy_index


def get_context(db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                user=Depends(staff)) -> Context:
    return Context(db, settings, user)


# ---------- Conversation ----------

@router.get("/status", response_model=CopilotStatus)
def status(llm: LLMGateway = Depends(get_llm), user=Depends(staff)):
    """Whether a language model answers or the offline rules, and questions to start with."""
    return service.status(llm, user)


@router.post("/ask", response_model=Reply)
def ask(body: Question, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
        llm: LLMGateway = Depends(get_llm), index: PolicyIndex = Depends(get_policy_index), user=Depends(staff)):
    return service.ask(db, settings, llm, index, user, body.message, body.conversation_id)


@router.get("/conversations", response_model=list[ConversationOut])
def conversations(db: Session = Depends(get_db), user=Depends(staff)):
    return service.conversations(db, user)


@router.delete("/conversations", status_code=204)
def delete_history(db: Session = Depends(get_db), user=Depends(staff)):
    service.delete_history(db, user)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation(conversation_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.conversation(db, user, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    service.delete_conversation(db, user, conversation_id)


# ---------- Proposed actions: confirm or cancel, nothing else (FR-AI-05) ----------

@router.post("/actions/{action_id}/confirm", response_model=ActionCard)
def confirm(action_id: int, body: Confirmation, ctx: Context = Depends(get_context)):
    return actions.confirm(ctx, action_id, body.reason, body.typed_name)


@router.post("/actions/{action_id}/cancel", response_model=ActionCard)
def cancel(action_id: int, ctx: Context = Depends(get_context)):
    return actions.cancel(ctx, action_id)


@router.post("/actions/{action_id}/choose", response_model=ActionCard)
def choose(action_id: int, body: ChoiceIn, ctx: Context = Depends(get_context)):
    """Choose one of several people or requests that fit; the action still needs a confirmation."""
    return actions.choose(ctx, action_id, body.option_id)


# ---------- Policies (FR-AI-02) ----------

@policy_router.get("", response_model=list[PolicySummary])
def list_policies(db: Session = Depends(get_db), user=Depends(staff)):
    return policies.list_policies(db, user)


@policy_router.post("", response_model=PolicyOut, status_code=201)
def create_policy(body: PolicyIn, db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings),
                  hr=Depends(hr_only)):
    return policies.create(db, settings, hr, body)


@policy_router.post("/upload", response_model=PolicyOut, status_code=201)
def upload_policy(file: UploadFile = File(...), title: str | None = Form(None), category: str = Form("General"),
                  db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings), hr=Depends(hr_only)):
    """A Markdown, text or PDF file. Not async: reading a PDF takes time and runs in a worker thread."""
    content = file.file.read(settings.app.max_upload_mb * 1024 * 1024 + 1)
    return policies.upload(db, settings, hr, title, category, file.filename or "policy", content)


@policy_router.get("/{policy_id}", response_model=PolicyOut)
def get_policy(policy_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return policies.get(db, user, policy_id)


@policy_router.put("/{policy_id}", response_model=PolicyOut)
def update_policy(policy_id: int, body: PolicyIn, db: Session = Depends(get_db),
                  settings: Settings = Depends(get_app_settings), hr=Depends(hr_only)):
    return policies.update(db, settings, hr, policy_id, body)


@policy_router.delete("/{policy_id}", status_code=204)
def delete_policy(policy_id: int, db: Session = Depends(get_db), hr=Depends(hr_only)):
    policies.delete(db, hr, policy_id)
