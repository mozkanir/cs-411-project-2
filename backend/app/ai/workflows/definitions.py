"""Workflow definitions: YAML files that describe a form and a list of steps (FR-AI-08, NFR-MOD-09, AD-31).

A definition can only combine what this file and ``actions.py`` know: five kinds of steps, a fixed set of
approvers, known events, and whitelisted actions. It contains no code and no expressions. Everything is checked
when the file is loaded, so a mistake is found before a person starts the workflow. A file with a mistake is
listed with its errors and cannot be started; the other workflows are not affected.

Jumps only go forward. A workflow therefore always ends, and no check for endless loops is needed at run time.
"""

import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.ai.workflows.actions import ACTIONS
from app.platform.roles import INTERNAL_ROLES, Role

log = logging.getLogger(__name__)

COMPLETED, REJECTED = "completed", "rejected"  # the two ends of every workflow
ENDS = (COMPLETED, REJECTED)

# Events that can start a workflow, with the parts of their payload a definition may use.
EVENTS: dict[str, set[str]] = {
    "employee.hired": {"employee_id", "user_id", "manager_user_id"},
    "employee.terminated": {"employee_id", "manager_user_id"},
    "employee.manager_changed": {"employee_id", "user_id", "manager_user_id"},
    "leave.approved": {"employee_id", "user_id", "start_date", "end_date"},
    "document.verified": {"user_id", "kind", "document_id", "start_date", "end_date", "issuer"},
}

_DURATION = re.compile(r"^(\d{1,5})([smhd])$")
_PLACEHOLDER = re.compile(r"\{(\w*)\}")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def duration(value: str) -> timedelta:
    """``30s``, ``1m``, ``2h`` or ``3d``."""
    match = _DURATION.match(value)
    if match is None:
        raise ValueError("a duration looks like 30s, 1m, 2h or 3d")
    return timedelta(**{_UNITS[match[2]]: int(match[1])})


def fill(text: str, values: dict[str, str]) -> str:
    """Replace ``{name}`` by a value. Plain replacement: nothing in a template is evaluated."""
    return _PLACEHOLDER.sub(lambda m: values.get(m[1], ""), text)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]


# ---------- Form and trigger ----------

class FormField(Strict):
    name: Name
    label: str = Field(min_length=1, max_length=80)
    type: Literal["text", "long_text", "number", "date", "boolean", "choice", "employee", "position"]
    required: bool = True
    options: list[str] = []
    help: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def _options(self):
        if (self.type == "choice") != bool(self.options):
            raise ValueError("options belong to fields of the type choice, and a choice needs options")
        return self


class EventTrigger(Strict):
    event: str
    requester: str = "user_id"        # the part of the event with the user the workflow is started for
    match: dict[str, str] = {}        # only events with these values
    fields: dict[str, str] = {}       # form field: part of the event

    @model_validator(mode="after")
    def _known(self):
        if self.event not in EVENTS:
            raise ValueError(f"unknown event '{self.event}'; known are {', '.join(sorted(EVENTS))}")
        unknown = ({self.requester} | set(self.match) | set(self.fields.values())) - EVENTS[self.event]
        if unknown:
            raise ValueError(f"the event {self.event} has no {', '.join(sorted(unknown))}")
        return self


# ---------- Steps ----------

class Step(Strict):
    id: Name
    title: str = Field(min_length=2, max_length=120)
    next: str | None = None  # default: the following step


def _check_person(value: str) -> str:
    kind, _, name = value.partition(":")
    if value in ("requester_manager", "requester") or (kind == "field" and name) \
            or (kind == "role" and name in INTERNAL_ROLES):
        return value
    raise ValueError("expected requester_manager, role:<role> or field:<employee field>")


Person = Annotated[str, Field(max_length=60)]


class ApprovalStep(Step):
    """A person decides. Without a decision in time, the step goes to ``escalate_to``."""

    type: Literal["approval"]
    approver: Person
    timeout: str | None = None
    escalate_to: Person | None = None
    approve_label: str = Field("Approve", max_length=30)
    on_reject: str = REJECTED

    _people = field_validator("approver", "escalate_to")(lambda v: v if v is None else _check_person(v))

    @model_validator(mode="after")
    def _times(self):
        if "requester" in (self.approver, self.escalate_to):
            raise ValueError("the requester cannot decide on their own workflow")
        if (self.timeout is None) != (self.escalate_to is None):
            raise ValueError("timeout and escalate_to belong together")
        if self.timeout:
            duration(self.timeout)
        return self


class NotifyStep(Step):
    type: Literal["notify"]
    to: Person
    message: str = Field(min_length=2, max_length=500)

    _people = field_validator("to")(_check_person)


class Constant(Strict):
    value: str


class ActionStep(Step):
    """Calls a service of another module through the registry in ``actions.py``."""

    type: Literal["action"]
    action: str
    arguments: dict[str, str | Constant] = Field({}, alias="with")  # argument: form field, or {value: constant}
    run_as: str | None = Field(None, alias="as")  # the approval step whose decider performs the action


class ConditionStep(Step):
    type: Literal["condition"]
    field: str
    operator: Literal["equals", "not_equals", "in", "greater_than", "less_than"] = "equals"
    value: bool | float | str | list[str]
    then: str | None = None            # default: the following step
    otherwise: str = Field(alias="else")


class TimerStep(Step):
    """Waits for a time, or until the day in a date field has come."""

    type: Literal["timer"]
    wait: str | None = None
    until: str | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.wait is None) == (self.until is None):
            raise ValueError("a timer has either wait or until")
        if self.wait:
            duration(self.wait)
        return self


AnyStep = Annotated[ApprovalStep | NotifyStep | ActionStep | ConditionStep | TimerStep, Field(discriminator="type")]


# ---------- The definition ----------

class WorkflowDefinition(Strict):
    key: Name
    name: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=3, max_length=500)
    start_roles: list[Role] = []  # who can start it by hand; empty: only events start it
    events: list[EventTrigger] = []
    fields: list[FormField] = Field([], max_length=20)
    steps: list[AnyStep] = Field(min_length=1, max_length=30)

    def field_named(self, name: str) -> FormField | None:
        return next((f for f in self.fields if f.name == name), None)

    def step(self, step_id: str):
        return next(s for s in self.steps if s.id == step_id)

    @model_validator(mode="after")
    def _consistent(self):
        errors = []
        ids = [s.id for s in self.steps]
        names = [f.name for f in self.fields]
        if len(set(ids)) != len(ids) or len(set(names)) != len(names):
            raise ValueError("step ids and field names must be unique")
        if set(ids) & set(ENDS):
            raise ValueError("completed and rejected are the ends of a workflow, not step ids")
        if not self.start_roles and not self.events:
            errors.append("the workflow needs start_roles or events, otherwise nobody can start it")
        if Role.CANDIDATE in self.start_roles:
            errors.append("candidates cannot start workflows")
        for trigger in self.events:
            if set(trigger.fields) - set(names):
                errors.append(f"event {trigger.event}: unknown form field")
            if {f.name for f in self.fields if f.required} - set(trigger.fields):
                errors.append(f"event {trigger.event}: every required field needs a value from the event")
        for i, step in enumerate(self.steps):
            errors += [f"step {step.id}: {e}" for e in self._step_errors(i, step, ids)]
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def _step_errors(self, i: int, step, ids: list[str]) -> list[str]:
        errors = []
        following = ids[i + 1] if i + 1 < len(ids) else COMPLETED
        if isinstance(step, ConditionStep):
            step.then = step.then or step.next or following
            targets = [step.then, step.otherwise]
        else:
            targets = [step.on_reject] if isinstance(step, ApprovalStep) else []
        step.next = step.next or following
        for target in {step.next, *targets}:
            if target not in ENDS and (target not in ids or ids.index(target) <= i):
                errors.append(f"'{target}' is not a later step, completed or rejected")

        def need(name: str, *types: str) -> None:
            field = self.field_named(name)
            if field is None:
                errors.append(f"there is no field '{name}'")
            elif types and field.type not in types:
                errors.append(f"the field '{name}' must be of the type {' or '.join(types)}")

        for person in (getattr(step, "approver", None), getattr(step, "escalate_to", None), getattr(step, "to", None)):
            if person and person.startswith("field:"):
                need(person.removeprefix("field:"), "employee")
        if isinstance(step, NotifyStep):
            for name in _PLACEHOLDER.findall(step.message):
                if name not in ("requester", "workflow"):
                    need(name)
        elif isinstance(step, TimerStep) and step.until:
            need(step.until, "date")
        elif isinstance(step, ConditionStep):
            need(step.field)
            errors += self._condition_errors(step)
        elif isinstance(step, ActionStep):
            errors += self._action_errors(step, ids[:i], need)
        return errors

    def _condition_errors(self, step: ConditionStep) -> list[str]:
        field = self.field_named(step.field)
        if field is None:
            return []
        values = step.value if isinstance(step.value, list) else [step.value]
        if (step.operator == "in") != isinstance(step.value, list):
            return ["only the operator 'in' takes a list of values, and it needs one"]
        if step.operator in ("greater_than", "less_than") and field.type != "number":
            return [f"{step.operator} needs a number field"]
        if field.type == "number" and any(isinstance(v, bool | str) for v in values):
            return ["a number field is compared with numbers"]
        if field.type == "boolean" and not all(isinstance(v, bool) for v in values):
            return ["a boolean field is compared with true or false"]
        if field.type == "choice" and not set(map(str, values)) <= set(field.options):
            return [f"'{step.field}' has no such option"]
        return []

    def _action_errors(self, step: ActionStep, earlier: list[str], need) -> list[str]:
        action = ACTIONS.get(step.action)
        if action is None:
            return [f"the action '{step.action}' is not allowed; allowed are {', '.join(sorted(ACTIONS))}"]
        errors = []
        if set(step.arguments) != set(action.arguments):
            errors.append(f"{step.action} needs exactly the arguments {', '.join(action.arguments)}")
        for name, source in step.arguments.items():
            types = action.arguments.get(name, ())
            if isinstance(source, Constant):
                if not {"text", "choice"} & set(types):
                    errors.append(f"the argument {name} must come from a form field")
            else:
                need(source, *types)
                field = self.field_named(source)
                if field and not field.required and name not in action.optional:
                    errors.append(f"the argument {name} needs a required field")
        if action.role is None:
            if step.run_as:
                errors.append(f"{step.action} always runs as the requester")
        else:
            # Who may perform the action is decided here and checked again when it runs.
            approval = self.step(step.run_as) if step.run_as in earlier else None
            allowed = {f"role:{action.role}"}
            if not isinstance(approval, ApprovalStep) \
                    or not {approval.approver, approval.escalate_to or approval.approver} <= allowed:
                errors.append(f"{step.action} needs 'as: <an earlier approval by role:{action.role}>'")
        return errors


# ---------- Loading ----------

@dataclass(frozen=True)
class LoadedFile:
    filename: str
    source: str
    definition: WorkflowDefinition | None
    errors: list[str]


def parse(source: str) -> tuple[WorkflowDefinition | None, list[str]]:
    """The definition in a YAML text, or the list of what is wrong with it."""
    try:
        if any(isinstance(token, yaml.AliasToken) for token in yaml.scan(source)):
            return None, ["YAML aliases (*name) are not supported"]
        data: Any = yaml.safe_load(source)
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        mark = getattr(error, "problem_mark", None)
        return None, [f"This is not valid YAML{f' (line {mark.line + 1})' if mark else ''}"]
    if not isinstance(data, dict):
        return None, ["The file must contain key: value pairs"]
    try:
        return WorkflowDefinition.model_validate(data), []
    except ValidationError as error:
        return None, [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg'].removeprefix('Value error, ')}".removeprefix(": ")
                      for e in error.errors()]


class WorkflowCatalog:
    """The definitions of one folder. A running workflow keeps a copy of its definition, so a changed file only
    affects workflows that are started after the next start of the application."""

    def __init__(self, folder: Path):
        self.files: list[LoadedFile] = []
        taken: set[str] = set()
        for path in sorted(folder.glob("*.yaml")):
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                source, definition, errors = "", None, ["The file cannot be read as UTF-8 text"]
            else:
                definition, errors = parse(source)
            if definition and definition.key in taken:
                definition, errors = None, [f"The key '{definition.key}' is already used by another file"]
            if definition:
                taken.add(definition.key)
            else:
                log.error("Workflow %s is not available: %s", path.name, "; ".join(errors))
            self.files.append(LoadedFile(path.name, source, definition, errors))

    @property
    def definitions(self) -> list[WorkflowDefinition]:
        return [f.definition for f in self.files if f.definition]

    def get(self, key: str) -> WorkflowDefinition | None:
        return next((d for d in self.definitions if d.key == key), None)
