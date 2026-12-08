"""State-changing actions: proposed by the model, checked by code, confirmed by a person (FR-AI-05, AD-30).

    proposal → validate arguments → find the records → check permission and preconditions → card → Confirm

- The model proposes a tool and arguments, nothing more. Names are resolved to records the user may act on.
- The card is built from database records and fixed texts in this file, never from text of the model.
- The validated arguments are stored on the server. Confirm runs exactly these, once, within ten minutes,
  without asking the model again; role and preconditions are checked a second time.
- A correction in the chat makes a new proposal, which replaces the old one: a user has one open action.
- There is no action that deletes personal data. Ending an employment archives the record (Module 1).

The services of Module 1 keep the final say: they run their own checks when the action is executed.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.ai import leave_rules
from app.ai.copilot import repository as repo
from app.ai.copilot.models import OPEN_ACTIONS, ActionDraft, ActionStatus
from app.ai.copilot.schemas import ActionCard, Answer, CardContent, CardPerson, Choice, Fact, Link
from app.ai.copilot.tools import Context, day, label, period, plural
from app.ai.llm.pseudonyms import Pseudonyms
from app.ai.names import person_name
from app.core_hr.calendar import working_days
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.leave.schemas import LeaveRequestCreate
from app.core_hr.requests import service as requests
from app.core_hr.requests.schemas import HRRequestCreate
from app.database import fold, utcnow
from app.errors import Conflict, DomainError, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.roles import INTERNAL_ROLES, Role

MAX_CHOICES = 6


class AskBack(Exception):
    """A detail is missing or fits nothing: the user gets this fixed text and no card."""


class NeedsChoice(Exception):
    """Several records fit: the user chooses one, and its id becomes the argument ``field``."""

    def __init__(self, field: str, choices: list[Choice]):
        super().__init__(field)
        self.field, self.choices = field, choices


@dataclass(frozen=True)
class Details:
    """What the card shows about the records behind an action."""

    target: CardPerson
    parameters: list[Fact]
    problem: str | None  # a failed precondition: the action cannot be confirmed
    entity: tuple[str, int | None]  # for the audit log


@dataclass(frozen=True)
class Action:
    name: str
    label: str
    description: str             # for the model
    roles: tuple[str, ...]
    risk: Literal["low", "medium", "high"]
    args: type[BaseModel]        # what the model may propose
    stored: type[BaseModel]      # the same plus the ids found by code
    question: str                # asked when details are missing
    consequences: Callable[[Any], list[str]]
    resolve: Callable[[Context, Any], None]
    describe: Callable[[Context, Any], Details]
    execute: Callable[[Context, Any, str | None], tuple[str, Link]]


# ---------- Finding people ----------

def _person(employee) -> CardPerson:
    return CardPerson(name=employee.full_name, detail=employee.department.name, employee_no=employee.employee_no)


def _pick_person(name: str, found: list) -> int:
    """The only match, or the only person with exactly this name or number; otherwise the user chooses."""
    if not found:
        raise AskBack(f"I found no employee called “{name}” for whom you can do this.")
    exact = [e for e in found if fold(name) in (fold(e.full_name), fold(e.employee_no))]
    if len(exact) == 1 or len(found) == 1:
        return (exact or found)[0].id
    if len(found) > MAX_CHOICES:
        raise AskBack(f"Many employees match “{name}”. Please give the full name or the employee number.")
    raise NeedsChoice("employee_id", [
        Choice(id=e.id, label=e.full_name, detail=f"{e.department_name} · {e.position_title} · {e.employee_no}")
        for e in found])


# ---------- Low risk: request leave ----------

class LeaveArgs(BaseModel):
    leave_type: str | None = Field(None, max_length=80, description="e.g. annual, sick or unpaid")
    start_date: date | None = Field(None, description="first day, YYYY-MM-DD")
    end_date: date | None = Field(None, description="last day, YYYY-MM-DD; leave out when days is given")
    days: int | None = Field(None, ge=1, le=260, description="number of working days")
    reason: str | None = Field(None, max_length=300, description="only if the user gave one; never medical details")


class StoredLeave(LeaveArgs):
    leave_type_id: int | None = None


REQUEST_LEAVE_QUESTION = ("Please tell me the kind of leave, the first day, and the last day or the number of days, "
                          "for example “annual leave from 15 January, 2 days”.")


def _end_after(start: date, days: int) -> date:
    """The last day of a leave of ``days`` working days."""
    current, left = start, days
    while True:
        left -= current.weekday() < 5
        if left <= 0:
            return current
        current += timedelta(days=1)


def _resolve_leave(ctx: Context, a: StoredLeave) -> None:
    types = leave.list_types(ctx.db, include_inactive=False)
    wanted = fold(a.leave_type or "").replace("leave", "").strip()
    found = [t for t in types if wanted and (wanted in fold(t.name) or wanted == fold(t.code))]
    if len(found) != 1:
        raise AskBack(f"Which kind of leave do you want: {', '.join(t.name for t in types)}?")
    if a.start_date is None or (a.end_date is None and a.days is None):
        raise AskBack(REQUEST_LEAVE_QUESTION)
    a.leave_type_id, a.leave_type = found[0].id, found[0].name
    if a.days:  # "make it 2 days" wins over the end date of the previous proposal
        try:
            a.end_date, a.days = _end_after(a.start_date, a.days), None
        except OverflowError:
            raise AskBack(REQUEST_LEAVE_QUESTION) from None
    if found[0].code == "SICK":
        a.reason = None  # a reason would be health data, and the request does not need it


def _describe_leave(ctx: Context, a: StoredLeave) -> Details:
    parameters = [Fact(label="Leave type", value=a.leave_type),
                  Fact(label="Dates", value=period(a.start_date, a.end_date))]
    problem = leave_rules.problem(ctx.db, ctx.user, ctx.me, a.leave_type_id, a.start_date, a.end_date)
    if a.start_date.year == a.end_date.year:
        parameters.append(Fact(label="Working days", value=str(working_days(a.start_date, a.end_date))))
    if a.reason:
        parameters.append(Fact(label="Reason", value=a.reason))
    return Details(_person(ctx.me), parameters, problem, ("employee", ctx.me.id))


def _execute_leave(ctx: Context, a: StoredLeave, _reason) -> tuple[str, Link]:
    request = leave.submit(ctx.db, ctx.user, LeaveRequestCreate(
        leave_type_id=a.leave_type_id, start_date=a.start_date, end_date=a.end_date, reason=a.reason))
    return (f"Your request was sent: {request.leave_type_name}, {plural(request.days, 'working day')}.",
            Link(label="Open leave", href="/leave.html"))


# ---------- Low risk: HR request ----------

class HRRequestArgs(BaseModel):
    category: Literal["employment_certificate", "salary_certificate", "document_update", "attendance_correction",
                      "personal_data", "other"] | None = None
    subject: str | None = Field(None, max_length=150, description="short title")
    details: str | None = Field(None, max_length=1500, description="what the user wrote, nothing added")


HR_REQUEST_QUESTION = "What should I ask HR for? For example: “I need an employment certificate for my bank”."


def _resolve_hr_request(_ctx: Context, a: HRRequestArgs) -> None:
    a.category, a.subject = a.category or "other", (a.subject or "").strip()
    if len(a.subject) < 3:
        if a.category == "other":
            raise AskBack(HR_REQUEST_QUESTION)
        a.subject = requests.CATEGORY_NAMES[a.category]


def _describe_hr_request(ctx: Context, a: HRRequestArgs) -> Details:
    parameters = [Fact(label="Category", value=requests.CATEGORY_NAMES[a.category]),
                  Fact(label="Subject", value=a.subject)]
    if a.details:
        parameters.append(Fact(label="Details", value=a.details))
    problem = None if ctx.me.is_active else "Former employees cannot submit HR requests"
    return Details(_person(ctx.me), parameters, problem, ("employee", ctx.me.id))


def _execute_hr_request(ctx: Context, a: HRRequestArgs, _reason) -> tuple[str, Link]:
    requests.submit(ctx.db, ctx.user, HRRequestCreate(category=a.category, subject=a.subject, details=a.details))
    return "Your request was sent to HR.", Link(label="Open HR requests", href="/requests.html")


# ---------- Medium risk: a manager decides on leave of the team ----------

class DecideLeaveArgs(BaseModel):
    employee: str | None = Field(None, max_length=200, description="the person, exactly as the user wrote it")
    decision: Literal["approve", "reject"] | None = None
    start_date: date | None = Field(None, description="first day of the request, only if the user said it")


class StoredDecision(DecideLeaveArgs):
    employee_id: int | None = None
    request_id: int | None = None


DECIDE_LEAVE_QUESTION = ("Whose leave request should I approve or reject? For example: “approve the leave request of "
                         "Ada Demir”.")


def _waiting(ctx: Context, employee_id: int) -> list:
    return leave.search(ctx.db, ctx.user, PageParams(1, 50), status="pending", employee_id=employee_id)[0]


def _resolve_decision(ctx: Context, a: StoredDecision) -> None:
    name = (a.employee or "").strip()
    if a.decision is None or not (name or a.employee_id):
        raise AskBack(DECIDE_LEAVE_QUESTION)
    team = {e.id: employees.to_summary(e) for e in employees.direct_reports(ctx.db, ctx.me)}
    if a.employee_id is None:
        a.employee_id = _pick_person(name, [e for e in team.values() if fold(name) in fold(e.full_name)
                                            or fold(name) == fold(e.employee_no)])
    if a.employee_id not in team:
        raise AskBack("You can only decide on leave requests of people who report to you.")
    a.employee = team[a.employee_id].full_name
    if a.request_id is None:
        waiting = [r for r in _waiting(ctx, a.employee_id) if a.start_date in (None, r.start_date)]
        if not waiting:
            raise AskBack(f"{a.employee} has no pending leave request{' from that day' if a.start_date else ''}.")
        if len(waiting) > 1:
            raise NeedsChoice("request_id", [
                Choice(id=r.id, label=period(r.start_date, r.end_date),
                       detail=f"{r.leave_type_name}, {plural(r.days, 'day')}") for r in waiting])
        a.request_id = waiting[0].id


def _describe_decision(ctx: Context, a: StoredDecision) -> Details:
    employee = employees.get(ctx.db, a.employee_id)
    parameters, problem = [Fact(label="Decision", value=label(a.decision))], None
    request = None
    if employee.manager_id != ctx.me.id:
        problem = "This person does not report to you"
    else:
        request = next((r for r in _waiting(ctx, employee.id) if r.id == a.request_id), None)
        if request is None:
            problem = "This request has already been decided or cancelled"
    if request is not None:
        parameters += [Fact(label="Leave type", value=request.leave_type_name),
                       Fact(label="Dates", value=period(request.start_date, request.end_date)),
                       Fact(label="Working days", value=str(request.days))]
        balance = next((b for b in leave.balances(ctx.db, ctx.user, employee.id, request.start_date.year)
                        if b.leave_type_id == request.leave_type_id), None)
        # "available" already counts this pending request.
        if a.decision == "approve" and balance and balance.available is not None and balance.available < 0:
            problem = f"Not enough balance: {plural(balance.available + request.days, 'day')} available"
    return Details(_person(employee), parameters, problem, ("leave_request", a.request_id))


def _execute_decision(ctx: Context, a: StoredDecision, reason) -> tuple[str, Link]:
    result = leave.decide(ctx.db, ctx.user, a.request_id, a.decision == "approve", reason)
    return (f"The leave request of {result.employee_name} was {result.status}.",
            Link(label="Open my team", href="/team.html"))


def _decision_consequences(a: StoredDecision) -> list[str]:
    return ["The employee is notified and sees your reason.",
            "The days are taken from the employee's balance." if a.decision == "approve"
            else "The reserved days go back to the employee's balance.",
            "You cannot change the decision afterwards."]


# ---------- High risk: end an employment ----------

class TerminateArgs(BaseModel):
    employee: str | None = Field(None, max_length=200, description="the person, exactly as the user wrote it")
    termination_date: date | None = Field(None, description="last day of employment, YYYY-MM-DD")


class StoredTermination(TerminateArgs):
    employee_id: int | None = None


TERMINATE_QUESTION = "Whose employment should end, and what is the last day? Please give the full name and the date."


def _resolve_termination(ctx: Context, a: StoredTermination) -> None:
    name = (a.employee or "").strip()
    if a.termination_date is None or (a.employee_id is None and len(name) < 2):
        raise AskBack(TERMINATE_QUESTION)
    if a.employee_id is None:
        params = PageParams(1, MAX_CHOICES + 1)
        found, _ = employees.search(ctx.db, ctx.user, params, query=name, status="active")
        if not found:  # someone who has left: the card explains it
            found, _ = employees.search(ctx.db, ctx.user, params, query=name)
        a.employee_id = _pick_person(name, found)
    a.employee = employees.get_for(ctx.db, ctx.user, a.employee_id).full_name


def _describe_termination(ctx: Context, a: StoredTermination) -> Details:
    employee = employees.get_for(ctx.db, ctx.user, a.employee_id)
    reports = len(employees.direct_reports(ctx.db, employee))
    problem = None
    if employee.user_id == ctx.user.id:
        problem = "You cannot end your own employment; another HR specialist has to do it"
    elif not employee.is_active:
        problem = "This employee has already left"
    elif a.termination_date < employee.hire_date:
        problem = "The termination date cannot be before the hire date"
    elif reports:
        problem = f"Assign the direct reports of this employee ({reports}) to another manager first"
    parameters = [Fact(label="Position", value=employee.position.title),
                  Fact(label="Employed since", value=day(employee.hire_date)),
                  Fact(label="Last day of employment", value=day(a.termination_date))]
    return Details(_person(employee), parameters, problem, ("employee", employee.id))


def _execute_termination(ctx: Context, a: StoredTermination, reason) -> tuple[str, Link]:
    if not ctx.user.has_any_role(Role.HR):  # the service of Module 1 leaves this check to its caller
        raise PermissionDenied("Only HR can end an employment")
    employee = employees.terminate(ctx.db, ctx.user, a.employee_id, a.termination_date, reason)
    return (f"The employment of {employee.full_name} ends on {day(a.termination_date)}. The record is archived.",
            Link(label="Open record", href=f"/employee.html?id={employee.id}"))


ACTIONS = {a.name: a for a in (
    Action(
        name="request_leave", label="Request leave", risk="low", roles=INTERNAL_ROLES,
        description="Prepare a leave request for the user. Give end_date or days, not both.",
        args=LeaveArgs, stored=StoredLeave, question=REQUEST_LEAVE_QUESTION,
        consequences=lambda a: ["The request goes to your manager (or HR) for a decision.",
                                "Paid leave days are reserved from your balance until then.",
                                "You can cancel the request on the leave page."],
        resolve=_resolve_leave, describe=_describe_leave, execute=_execute_leave),
    Action(
        name="create_hr_request", label="Send a request to HR", risk="low", roles=INTERNAL_ROLES,
        description="Prepare a request to HR for the user, e.g. a certificate or a correction.",
        args=HRRequestArgs, stored=HRRequestArgs, question=HR_REQUEST_QUESTION,
        consequences=lambda a: ["HR sees the request and answers it.",
                                "You can cancel it on the requests page until HR starts."],
        resolve=_resolve_hr_request, describe=_describe_hr_request, execute=_execute_hr_request),
    Action(
        name="decide_team_leave", label="Decide on a leave request", risk="medium", roles=(Role.MANAGER,),
        description="Prepare approving or rejecting a pending leave request of someone in the manager's team.",
        args=DecideLeaveArgs, stored=StoredDecision, question=DECIDE_LEAVE_QUESTION,
        consequences=_decision_consequences,
        resolve=_resolve_decision, describe=_describe_decision, execute=_execute_decision),
    Action(
        name="terminate_employee", label="End an employment", risk="high", roles=(Role.HR,),
        description="Prepare ending the employment of an employee (HR only).",
        args=TerminateArgs, stored=StoredTermination, question=TERMINATE_QUESTION,
        consequences=lambda a: [
            "The employment and the current contract end on the date above.",
            "The person can no longer sign in from the moment you confirm, even if the date is later.",
            "The offboarding checklist starts and the responsible people are notified.",
            "This cannot be undone here. The record is archived, not deleted."],
        resolve=_resolve_termination, describe=_describe_termination, execute=_execute_termination),
)}


# ---------- From a proposal to a card ----------

TEXTS = {ActionStatus.PENDING: "Please check this and confirm. Nothing has been changed yet.",
         ActionStatus.BLOCKED: "I prepared this, but it is not possible at the moment.",
         ActionStatus.CHOOSING: "Which one do you mean?"}


@dataclass
class Proposal:
    """A checked proposal that is not stored yet."""

    tool: str
    arguments: str
    status: ActionStatus
    card: CardContent


def _check(ctx: Context, action: Action, args: BaseModel) -> Proposal:
    """Resolve the arguments and build the card from database records."""
    card = CardContent(
        tool=action.name, label=action.label, risk=action.risk,
        requester=CardPerson(name=person_name(ctx.db, ctx.user), detail=", ".join(sorted(ctx.user.role_names))),
        consequences=action.consequences(args), needs_reason=action.risk != "low", needs_name=action.risk == "high")
    try:
        action.resolve(ctx, args)
    except NeedsChoice as choice:
        card.choice_field, card.choices = choice.field, choice.choices
        status = ActionStatus.CHOOSING
    else:
        details = action.describe(ctx, args)
        card.target, card.parameters, card.problem = details.target, details.parameters, details.problem
        status = ActionStatus.BLOCKED if details.problem else ActionStatus.PENDING
    return Proposal(action.name, args.model_dump_json(), status, card)


def propose(ctx: Context, tool: str, raw: dict, people: Pseudonyms) -> tuple[Answer, Proposal | None]:
    """Check what the model proposed. ``raw`` is untrusted: arguments that were not offered, such as an id or
    another user, are ignored."""
    action = ACTIONS[tool]
    if not ctx.user.has_any_role(*action.roles):
        raise PermissionDenied("You do not have permission to perform this action")
    try:
        args = action.stored(**action.args.model_validate(raw).model_dump())
        if getattr(args, "employee", None):  # "Person A" stands for someone this code named before
            person_id = people.person_id(args.employee.strip())
            args.employee = people.decode(args.employee)
            if person_id and person_id > 0:
                args.employee_id = person_id
        proposal = _check(ctx, action, args)
    except ValidationError:
        return Answer(kind="question", text=action.question), None
    except AskBack as question:
        return Answer(kind="question", text=str(question)), None
    return Answer(kind="action", text=TEXTS[proposal.status]), proposal


def _expiry(ctx: Context):
    return utcnow() + timedelta(minutes=ctx.settings.ai.copilot.action_minutes)


def store(ctx: Context, proposal: Proposal, conversation_id: int) -> ActionDraft:
    """Keep the proposal for Confirm; it replaces the user's previous open action."""
    repo.replace_open_actions(ctx.db, ctx.user.id)
    return repo.add(ctx.db, ActionDraft(
        user_id=ctx.user.id, conversation_id=conversation_id, tool=proposal.tool, arguments=proposal.arguments,
        card=proposal.card.model_dump_json(), status=proposal.status, expires_at=_expiry(ctx)))


def previous_proposal(db: Session, user, conversation_id: int, people: Pseudonyms) -> dict | None:
    """The open proposal as the model may see it again for a correction: tool and arguments, names as labels."""
    draft = repo.open_action(db, user.id, conversation_id, utcnow())
    if draft is None:
        return None
    action = ACTIONS[draft.tool]
    stored = action.stored.model_validate_json(draft.arguments)
    arguments = stored.model_dump(mode="json", include=set(action.args.model_fields), exclude_none=True)
    if "employee" in arguments:
        # Not chosen yet (-1): the label stands for the name as the user typed it.
        arguments["employee"] = people.add(stored.employee_id or -1, arguments["employee"])
    return {"tool": draft.tool, "arguments": arguments}


# ---------- Confirm, cancel, choose ----------

REFUSALS = {
    ActionStatus.CHOOSING: "Choose one of the options first",
    ActionStatus.PENDING: "This action does not need a choice",
    ActionStatus.BLOCKED: "This action is not possible at the moment",
    ActionStatus.EXECUTED: "This action has already been carried out",
    ActionStatus.FAILED: "This action was refused; ask for it again",
    ActionStatus.CANCELLED: "This action was cancelled",
    ActionStatus.REPLACED: "A newer proposal replaced this action",
    ActionStatus.EXPIRED: "This action has expired; ask for it again",
}


def _status(draft: ActionDraft) -> ActionStatus:
    if draft.status in OPEN_ACTIONS and draft.expires_at <= utcnow():
        return ActionStatus.EXPIRED
    return ActionStatus(draft.status)


def card_out(draft: ActionDraft) -> ActionCard:
    return ActionCard(**CardContent.model_validate_json(draft.card).model_dump(), id=draft.id,
                      status=_status(draft), expires_at=draft.expires_at)


def _own(ctx: Context, action_id: int, *allowed: ActionStatus) -> tuple[ActionDraft, Action]:
    """The user's own action in one of the allowed states. Someone else's action does not exist for them."""
    draft = repo.get_action(ctx.db, ctx.user.id, action_id)
    if draft is None:
        raise NotFound("Action not found")
    if _status(draft) not in allowed:
        raise Conflict(REFUSALS[_status(draft)])
    return draft, ACTIONS[draft.tool]


def _require_role(ctx: Context, action: Action) -> None:
    if not ctx.user.has_any_role(*action.roles):  # the roles may have changed since the proposal
        raise PermissionDenied("You do not have permission to perform this action")


def _close(draft: ActionDraft, status: ActionStatus, **changes) -> None:
    draft.status = status
    draft.card = CardContent.model_validate_json(draft.card).model_copy(update=changes).model_dump_json()


def confirm(ctx: Context, action_id: int, reason: str | None, typed_name: str | None) -> ActionCard:
    """Run exactly the stored action, once."""
    db, user = ctx.db, ctx.user
    draft, action = _own(ctx, action_id, ActionStatus.PENDING)
    _require_role(ctx, action)
    stored = action.stored.model_validate_json(draft.arguments)
    details = action.describe(ctx, stored)
    if details.problem:  # something changed since the card was shown
        _close(draft, ActionStatus.BLOCKED, problem=details.problem)
        db.commit()
        raise Conflict(details.problem)
    if action.risk != "low" and len(reason or "") < 2:
        raise ValidationFailed("Please give a reason")
    if action.risk == "high" and typed_name != details.target.name:
        raise ValidationFailed("Type the full name exactly as it is shown to confirm")

    # The claim and the audit entry are saved by the commit of the called service, together with the action.
    if not repo.claim(db, draft.id, utcnow()):
        raise Conflict("This action was already used or replaced")
    audit.record(db, "copilot.action_confirmed", user, *details.entity,
                 f"{action.name} ({action.risk} risk), proposal {draft.id}")
    try:
        result, link = action.execute(ctx, stored, reason)
    except DomainError as error:
        db.rollback()
        _close(draft, ActionStatus.FAILED, problem=error.message)
        audit.record(db, "copilot.action_failed", user, *details.entity, f"{action.name}, proposal {draft.id}")
        db.commit()
        raise
    db.refresh(draft)
    _close(draft, ActionStatus.EXECUTED, result=result, link=link)
    db.commit()
    return card_out(draft)


def cancel(ctx: Context, action_id: int) -> ActionCard:
    draft, _ = _own(ctx, action_id, *OPEN_ACTIONS)
    _close(draft, ActionStatus.CANCELLED)
    audit.record(ctx.db, "copilot.action_cancelled", ctx.user, "copilot_action", draft.id, draft.tool)
    ctx.db.commit()
    return card_out(draft)


def choose(ctx: Context, action_id: int, option_id: int) -> ActionCard:
    """The user chose one of several people or requests: check again and show the complete card."""
    draft, action = _own(ctx, action_id, ActionStatus.CHOOSING)
    _require_role(ctx, action)
    card = CardContent.model_validate_json(draft.card)
    if option_id not in {c.id for c in card.choices}:
        raise ValidationFailed("Choose one of the options")
    args = action.stored.model_validate_json(draft.arguments)
    setattr(args, card.choice_field, option_id)
    try:
        proposal = _check(ctx, action, args)
    except AskBack as question:  # e.g. the chosen person has no pending request
        _close(draft, ActionStatus.BLOCKED, problem=str(question), choices=[], choice_field=None)
    else:
        draft.arguments, draft.card, draft.status = proposal.arguments, proposal.card.model_dump_json(), proposal.status
    draft.expires_at = _expiry(ctx)
    ctx.db.commit()
    return card_out(draft)
