"""What an action step of a workflow may do (FR-AI-08, NFR-SEC-07, AD-31).

A YAML file can only name an entry of this registry; it cannot reach any other function. Every action calls the
service of the module that owns the data, with a real user: the requester, or the person who approved the step
named in the definition. The checks of that module apply as if the user had used its own page.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.leave.schemas import LeaveRequestCreate
from app.core_hr.requests import service as requests
from app.core_hr.requests.schemas import HRRequestCreate
from app.errors import PermissionDenied, ValidationFailed
from app.platform.roles import Role


@dataclass(frozen=True)
class ActionContext:
    db: Session
    actor: Any       # the user who performs the action
    requester: Any   # the user who started the workflow


@dataclass(frozen=True)
class WorkflowAction:
    name: str
    label: str
    arguments: dict[str, tuple[str, ...]]  # argument: types of the form fields that fit
    role: Role | None                      # None: performed as the requester
    run: Callable[[ActionContext, dict[str, Any]], str]  # returns a sentence for the history
    optional: frozenset[str] = frozenset()  # arguments that may come from an empty field


def _request_leave(ctx: ActionContext, a: dict) -> str:
    """A leave request of the requester; the manager decides on it as always (Module 1)."""
    leave_type = next((t for t in leave.list_types(ctx.db, include_inactive=False) if t.code == a["leave_type"]), None)
    if leave_type is None:
        raise ValidationFailed(f"There is no active leave type with the code {a['leave_type']}")
    try:
        data = LeaveRequestCreate(leave_type_id=leave_type.id, start_date=a["start_date"], end_date=a["end_date"])
    except ValidationError as error:
        raise ValidationFailed(error.errors()[0]["msg"].removeprefix("Value error, ")) from None
    request = leave.submit(ctx.db, ctx.actor, data)
    return f"Leave request {request.id} was created"


def _transfer(ctx: ActionContext, a: dict) -> str:
    """Moves the requester to another position. Module 1 checks open seats and the reporting line, and writes
    the job history; its service leaves the role check to the caller."""
    if not ctx.actor.has_any_role(Role.HR):
        raise PermissionDenied("Only HR can transfer an employee")
    if ctx.actor.id == ctx.requester.id:
        raise PermissionDenied("Nobody can transfer themselves")
    employee = employees.get_own(ctx.db, ctx.requester)
    changes = {"position_id": a["position"], "manager_id": a["manager"], "change_date": date.fromisoformat(a["date"])}
    employees.update_employee(ctx.db, ctx.actor, employee.id, changes)
    return "The position and the manager were changed"


def _create_hr_request(ctx: ActionContext, a: dict) -> str:
    try:
        data = HRRequestCreate(category=a["category"], subject=a["subject"], details=a["details"])
    except ValidationError:
        raise ValidationFailed("The HR request has no valid category or subject") from None
    request = requests.submit(ctx.db, ctx.actor, data)
    return f"HR request {request.id} was created"


ACTIONS = {a.name: a for a in (
    WorkflowAction("leave.request", "Create a leave request", role=None, run=_request_leave,
                   arguments={"leave_type": ("text", "choice"), "start_date": ("date",), "end_date": ("date",)}),
    WorkflowAction("employee.transfer", "Change position and manager", role=Role.HR, run=_transfer,
                   arguments={"position": ("position",), "manager": ("employee",), "date": ("date",)}),
    WorkflowAction("hr_request.create", "Create an HR request", role=None, run=_create_hr_request,
                   arguments={"category": ("text", "choice"), "subject": ("text", "choice"),
                              "details": ("text", "long_text")}, optional=frozenset({"details"})),
)}
