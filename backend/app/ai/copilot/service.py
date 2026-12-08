"""The HR Copilot (FR-AI-01, FR-AI-03…07): one question in, one checked answer out.

    question → policy passages (BM25) → one call to the model → tool call | policy answer → checked by code

The model has no access to data. It chooses one of the tools offered for the user's roles, or writes an answer
from the passages. What the code enforces, whatever the model was talked into (NFR-SEC-06):

- only tools of the user's roles are offered and executed, always with the signed-in user;
- text of the model is shown only if it cites a passage that was really found; everything else becomes
  "I don't know";
- changes need a card and a confirmation by the user (``actions.py``).
"""

import re
from datetime import date, timedelta

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai.copilot import actions, prompting
from app.ai.copilot import repository as repo
from app.ai.copilot import rules  # noqa: F401  (registers the offline rule)
from app.ai.copilot.models import ActionDraft, Conversation, Message
from app.ai.copilot.retrieval import Passage, PolicyIndex
from app.ai.copilot.schemas import (
    Answer,
    ConversationDetail,
    ConversationOut,
    CopilotStatus,
    Link,
    MessageOut,
    Reply,
    Source,
)
from app.ai.copilot.tools import READ_TOOLS, Context, specification
from app.ai.llm import prompts
from app.ai.llm.gateway import LLMGateway
from app.ai.llm.pseudonyms import Pseudonyms
from app.ai.llm.types import LLMReply, Task, ToolCall
from app.config import Settings
from app.core_hr.employees import service as employees
from app.database import utcnow
from app.errors import DomainError, NotFound
from app.platform.roles import Role

HR_LINK = Link(label="Ask HR", href="/requests.html")
UNKNOWN = Answer(kind="unknown", link=HR_LINK,
                 text="I don't know – please contact HR. I found no policy that answers this question.")
REFUSED = Answer(kind="refused", text="I can only show you your own data and what your role allows. Personal data of "
                                      "other people is not available here.")


# ---------- Asking ----------

def tool_specifications(user) -> list[dict]:
    """The tools of the user's roles; the model does not learn that others exist."""
    return [specification(t.name, t.description, t.args) for t in (*READ_TOOLS.values(), *actions.ACTIONS.values())
            if user.has_any_role(*t.roles)]


def _known_people(db: Session, user) -> Pseudonyms:
    """Names the model does not need to see: a manager's direct reports become "Person A" (NFR-PRV-12)."""
    people = Pseudonyms()
    if user.has_any_role(Role.MANAGER):
        me = employees.viewer_record(db, user)
        for employee in employees.direct_reports(db, me) if me else []:
            people.add(employee.id, employee.full_name)
    return people


def _passages(db: Session, index: PolicyIndex, question: str, earlier: list[str]) -> list[Passage]:
    if earlier and re.match(r"\W*(and|but|what about|how about)\b", question, re.IGNORECASE):
        question = f"{earlier[-1]} {question}"  # "and for part-time employees?"
    return index.search(db, question)


def ask(db: Session, settings: Settings, llm: LLMGateway, index: PolicyIndex, user, question: str,
        conversation_id: int | None = None) -> Reply:
    conversation = _own(db, user, conversation_id) if conversation_id else None
    ctx = Context(db, settings, user)
    people = _known_people(db, user)
    earlier, proposal = [], None
    if conversation:
        earlier = repo.last_questions(db, conversation.id, settings.ai.copilot.earlier_questions)
        proposal = actions.previous_proposal(db, user, conversation.id, people)
    passages = _passages(db, index, question, earlier)

    prompt = prompts.load("copilot", today=f"{date.today():%A, %Y-%m-%d}", roles=", ".join(user.role_names))
    content = prompting.render(people.encode(question), [people.encode(q) for q in earlier], proposal, passages)
    messages = [{"role": "system", "content": prompt.text}, {"role": "user", "content": content}]
    db.commit()  # gives the database connection back while the model thinks
    reply = llm.complete(db, user, Task.COPILOT, messages, tools=tool_specifications(user), prompt_id=prompt.id)

    if reply.tool_calls:
        answer, proposed = _use_tool(ctx, reply.tool_calls[0], people)
    else:
        answer, proposed = _policy_answer(reply, passages), None
    answer.offline = reply.offline

    if conversation is None:
        conversation = repo.add(db, Conversation(user_id=user.id, title=question[:80], last_message_at=utcnow()))
    conversation.last_message_at = utcnow()
    draft = actions.store(ctx, proposed, conversation.id) if proposed else None
    asked = repo.add(db, Message(conversation_id=conversation.id, from_user=True, content=question))
    answered = repo.add(db, Message(conversation_id=conversation.id, from_user=False, content=answer.model_dump_json(),
                                    action_id=draft.id if draft else None))
    db.commit()
    return Reply(conversation_id=conversation.id, question=_message_out(asked), answer=_message_out(answered, draft))


def _use_tool(ctx: Context, call: ToolCall, people: Pseudonyms) -> tuple[Answer, actions.Proposal | None]:
    try:
        if call.name in actions.ACTIONS:
            return actions.propose(ctx, call.name, call.arguments, people)
        tool = READ_TOOLS[call.name]
        if not ctx.user.has_any_role(*tool.roles):
            return REFUSED.model_copy(), None
        try:
            args = tool.args.model_validate(call.arguments)
        except ValidationError:
            args = tool.args()
        return tool.run(ctx, args), None
    except DomainError as error:  # e.g. the account has no employee record
        return Answer(kind="refused", text=error.message), None


# ---------- Grounded answers (FR-AI-01) ----------

_CITATION = re.compile(r"\s*[\[【]\s*(\d+(?:\s*,\s*\d+)*)(?:†[^\]】]*)?\s*[\]】]")


def _policy_answer(reply: LLMReply, passages: list[Passage]) -> Answer:
    """Text of the model is only shown with a source that was really found for this question."""
    if prompting.NO_ACCESS in reply.text:
        return REFUSED.model_copy()
    if prompting.NO_ANSWER in reply.text:
        return UNKNOWN.model_copy()
    cited: set[int] = set()

    def keep_valid(match: re.Match) -> str:
        numbers = [n for n in map(int, match[1].split(",")) if 1 <= n <= len(passages)]
        cited.update(numbers)
        return "".join(f" [{n}]" for n in numbers)

    text = _CITATION.sub(keep_valid, reply.text).strip()
    if not cited:
        return UNKNOWN.model_copy()
    return Answer(kind="policy", text=text, sources=[
        Source(number=n, document_id=p.document_id, title=p.title, heading=p.heading, excerpt=p.text)
        for n, p in enumerate(passages, 1) if n in cited])


# ---------- History (FR-AI-06) ----------

def _own(db: Session, user, conversation_id: int) -> Conversation:
    conversation = repo.get_conversation(db, user.id, conversation_id)
    if conversation is None:
        raise NotFound("Conversation not found")
    return conversation


def _message_out(message: Message, draft: ActionDraft | None = None) -> MessageOut:
    answer = None if message.from_user else Answer.model_validate_json(message.content)
    return MessageOut(id=message.id, from_user=message.from_user, created_at=message.created_at,
                      text=answer.text if answer else message.content, answer=answer,
                      action=actions.card_out(draft) if draft else None)


def conversations(db: Session, user) -> list[Conversation]:
    return repo.conversations(db, user.id)


def conversation(db: Session, user, conversation_id: int) -> ConversationDetail:
    found = _own(db, user, conversation_id)
    drafts = repo.actions(db, found.id)
    return ConversationDetail(**ConversationOut.model_validate(found).model_dump(),
                              messages=[_message_out(m, drafts.get(m.action_id)) for m in repo.messages(db, found.id)])


def delete_conversation(db: Session, user, conversation_id: int) -> None:
    _own(db, user, conversation_id)
    repo.delete_conversations(db, user.id, conversation_id)
    db.commit()


def delete_history(db: Session, user) -> int:
    deleted = repo.delete_conversations(db, user.id)
    db.commit()
    return deleted


def delete_expired(db: Session, settings: Settings) -> int:
    """Conversations are deleted after the retention period; runs when the application starts."""
    deleted = repo.delete_conversations(db, before=utcnow() - timedelta(days=settings.ai.copilot.history_days))
    db.commit()
    return deleted


# ---------- Status ----------

SUGGESTIONS = [
    ((Role.HR,), "What is HR's open workload?"),
    ((Role.PAYROLL,), "What is the status of the payroll runs?"),
    ((Role.HR, Role.EXECUTIVE), "What is our headcount?"),
    ((Role.MANAGER,), "Who is on leave in my team today?"),
    ((Role.MANAGER,), "Which leave requests of my team are pending?"),
    ((), "How many leave days do I have left?"),
    ((), "How many days can I work remotely?"),
    ((), "I need an employment certificate for my bank"),
    ((), "Which trainings do you recommend for me?"),
]


def status(llm: LLMGateway, user) -> CopilotStatus:
    state = llm.status(Task.COPILOT)
    fitting = [text for roles, text in SUGGESTIONS if not roles or user.has_any_role(*roles)]
    return CopilotStatus(offline=state.offline, provider=state.provider, model=state.model, suggestions=fitting[:5])
