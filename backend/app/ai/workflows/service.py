"""Starting, following and deciding workflows (FR-AI-08…12). The steps themselves run in ``engine.py``.

Who sees a workflow: the person who started it, everyone who was asked to decide in it, and HR. For anybody else
it does not exist. Nobody decides on their own workflow.
"""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.ai.names import person_name
from app.ai.workflows import engine
from app.ai.workflows import repository as repo
from app.ai.workflows.definitions import (
    ActionStep,
    ApprovalStep,
    FormField,
    NotifyStep,
    WorkflowCatalog,
    WorkflowDefinition,
    parse,
)
from app.ai.workflows.models import InstanceStatus, StepStatus, WorkflowInstance, WorkflowStep
from app.ai.workflows.schemas import (
    DefinitionCheck,
    DefinitionFile,
    FieldValue,
    HistoryEntry,
    InboxItem,
    InstanceDetail,
    InstanceOut,
    StepOut,
    WorkflowOut,
)
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.errors import Conflict, DomainError, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.roles import Role

ROLE_NAMES = {Role.HR: "HR", Role.ADMIN: "IT / Administration"}
CHANGED_MEANWHILE = "Someone else has just changed this workflow; please reload"


# ---------- Definitions ----------

def role_name(role: str) -> str:
    return ROLE_NAMES.get(role, str(role).capitalize())


def _who(definition: WorkflowDefinition, person: str | None) -> str | None:
    if person is None:
        return None
    kind, _, name = person.partition(":")
    if kind == "role":
        return role_name(name)
    if kind == "field":
        return definition.field_named(name).label
    return "Requester's manager" if person == "requester_manager" else "Requester"


def _workflow_out(definition: WorkflowDefinition, user) -> WorkflowOut:
    steps = []
    for s in definition.steps:
        who = s.approver if isinstance(s, ApprovalStep) else s.to if isinstance(s, NotifyStep) else None
        steps.append(StepOut(id=s.id, title=s.title, type=s.type, who=_who(definition, who),
                             timeout=getattr(s, "timeout", None),
                             escalate_to=_who(definition, getattr(s, "escalate_to", None))))
    return WorkflowOut(key=definition.key, name=definition.name, description=definition.description,
                       fields=definition.fields, steps=steps, can_start=user.has_any_role(*definition.start_roles))


def startable(catalog: WorkflowCatalog, user) -> list[WorkflowOut]:
    return [_workflow_out(d, user) for d in catalog.definitions if user.has_any_role(*d.start_roles)]


def definition_files(catalog: WorkflowCatalog, user) -> list[DefinitionFile]:
    """All files with their source and errors (HR)."""
    return [DefinitionFile(filename=f.filename, source=f.source, errors=f.errors,
                           workflow=_workflow_out(f.definition, user) if f.definition else None,
                           events=[t.event for t in f.definition.events] if f.definition else [])
            for f in catalog.files]


def check_definition(user, source: str) -> DefinitionCheck:
    """Check a YAML text without saving it (HR)."""
    definition, errors = parse(source)
    return DefinitionCheck(valid=definition is not None, errors=errors,
                           workflow=_workflow_out(definition, user) if definition else None)


# ---------- Form values ----------

def _read_value(db: Session, field: FormField, value: Any) -> tuple[Any, str]:
    """The value to store and the same value for people to read."""
    if field.type in ("text", "long_text", "choice"):
        value = str(value).strip()
        if len(value) > (2000 if field.type == "long_text" else 200):
            raise ValueError("is too long")
        if field.type == "choice" and value not in field.options:
            raise ValueError(f"must be one of {', '.join(field.options)}")
        return value, value
    if field.type == "boolean":
        if not isinstance(value, bool):
            raise ValueError("must be yes or no")
        return value, "Yes" if value else "No"
    if field.type == "date":
        value = date.fromisoformat(str(value))
        return value.isoformat(), f"{value.day} {value:%b %Y}"
    if isinstance(value, bool):
        raise ValueError("must be a number")
    if field.type == "number":
        value = float(value)
        if not abs(value) < 1e12:
            raise ValueError("is not a possible number")
        return value, f"{value:g}" if value % 1 else f"{value:.0f}"
    if field.type == "employee":
        employee = employees.get(db, int(value))
        if not employee.is_active:
            raise ValueError("must be an active employee")
        return employee.id, employee.full_name
    position = organization.get_position(db, int(value))
    return position.id, f"{position.title}, {organization.get_department(db, position.department_id).name}"


def read_form(db: Session, definition: WorkflowDefinition, data: dict[str, Any], requester) -> tuple[dict, dict]:
    """Check the form against the definition; returns the values and their readable form."""
    unknown = set(data) - {f.name for f in definition.fields}
    if unknown:
        raise ValidationFailed(f"Unknown field: {', '.join(sorted(unknown))}")
    values, labels = {}, {}
    for field in definition.fields:
        value = data.get(field.name)
        if value is None or (isinstance(value, str) and not value.strip()):
            if field.required:
                raise ValidationFailed(f"{field.label}: please fill this in")
            values[field.name] = None
            continue
        try:
            values[field.name], labels[field.name] = _read_value(db, field, value)
        except (ValueError, TypeError, OverflowError) as error:
            reason = str(error) if field.type in ("text", "long_text", "choice", "boolean", "employee") \
                and not isinstance(error, TypeError) and "invalid literal" not in str(error) else "is not valid"
            raise ValidationFailed(f"{field.label}: {reason}") from None
        except DomainError as error:
            raise ValidationFailed(f"{field.label}: {error.message}") from None
    # Someone who is asked to decide because of the form cannot be the requester.
    me = employees.viewer_record(db, requester)
    for step in definition.steps:
        if isinstance(step, ApprovalStep) and step.approver.startswith("field:"):
            name = step.approver.removeprefix("field:")
            if me is not None and values.get(name) == me.id:
                raise ValidationFailed(f"{definition.field_named(name).label}: you cannot choose yourself")
    return values, labels


# ---------- Starting ----------

def start(db: Session, catalog: WorkflowCatalog, user, key: str, data: dict[str, Any]) -> InstanceDetail:
    definition = catalog.get(key)
    if definition is None or not user.has_any_role(*definition.start_roles):
        raise NotFound("Workflow not found")
    needs_record = any(isinstance(s, ActionStep) for s in definition.steps) or any(
        isinstance(s, ApprovalStep) and s.approver == "requester_manager" for s in definition.steps)
    if needs_record:
        employees.get_own(db, user)  # a clear message for accounts without an employee record
    values, labels = read_form(db, definition, data, user)
    instance = engine.create(db, definition, user, values, labels, actor=user)
    db.commit()
    engine.run(db, instance.id)
    return detail(db, user, instance.id)


# ---------- Reading ----------

def _waiting_for(step: WorkflowStep | None) -> str | None:
    if step is None:
        return None
    return step.assignee_name or (role_name(step.assignee_role) if step.assignee_role else None)


def _short(instance: WorkflowInstance) -> str | None:
    """The first two short answers of the form, so that requests of one workflow can be told apart in a list:
    "Monitor · 27 inch", "7 Dec 2026 – 9 Dec 2026". Free text (the reason) is left out. The list is shown only to
    people who may open the request, and they see these fields there anyway."""
    definition, labels = engine.definition_of(instance), engine.labels_of(instance)
    shown = [f for f in definition.fields if f.type not in ("long_text", "boolean") and labels.get(f.name)][:2]
    if not shown:
        return None
    separator = " – " if all(f.type == "date" for f in shown) else " · "
    return separator.join(labels[f.name] for f in shown)[:120]


def _summary(instance: WorkflowInstance, waiting: WorkflowStep | None) -> dict:
    return dict(id=instance.id, workflow_key=instance.workflow_key, workflow_name=instance.workflow_name,
                summary=_short(instance), requester_name=instance.requester_name, status=instance.status,
                step_title=waiting.title if waiting else None, waiting_for=_waiting_for(waiting),
                due_at=waiting.due_at if waiting else None, escalated=bool(waiting and waiting.escalated),
                created_at=instance.created_at, finished_at=instance.finished_at)


def search(db: Session, user, params: PageParams, scope: str, status: str | None, key: str | None):
    if scope == "all" and not user.has_any_role(Role.HR):
        raise PermissionDenied("Only HR can see all workflows")
    items, total = repo.instances(db, params, None if scope == "all" else user.id, status, key)
    waiting = repo.waiting_steps(db, [i.id for i in items])
    return [InstanceOut(**_summary(i, waiting.get(i.id))) for i in items], total


def inbox(db: Session, user) -> list[InboxItem]:
    """Everything that waits for a decision of this user, across all workflows (FR-AI-10)."""
    return [InboxItem(**_summary(instance, step), step_id=step.id, approve_label=_approve_label(instance, step))
            for step, instance in repo.inbox(db, user.id, user.role_names)]


def _approve_label(instance: WorkflowInstance, step: WorkflowStep) -> str:
    return engine.definition_of(instance).step(step.step_key).approve_label


def _may_decide(user, instance: WorkflowInstance, step: WorkflowStep | None) -> bool:
    return step is not None and step.kind == "approval" and step.status == StepStatus.WAITING \
        and instance.status == InstanceStatus.RUNNING and instance.requester_id != user.id \
        and (step.assignee_user_id == user.id or (step.assignee_role is not None and user.has_any_role(step.assignee_role)))


def _visible(db: Session, user, instance_id: int) -> tuple[WorkflowInstance, list[WorkflowStep]]:
    instance = repo.get_instance(db, instance_id)
    history = repo.steps(db, instance_id) if instance else []
    if instance is None or not (
            instance.requester_id == user.id or user.has_any_role(Role.HR)
            or any(user.id in (s.assignee_user_id, s.decided_by_id) or _may_decide(user, instance, s) for s in history)):
        raise NotFound("Workflow not found")
    return instance, history


def detail(db: Session, user, instance_id: int) -> InstanceDetail:
    instance, history = _visible(db, user, instance_id)
    waiting = next((s for s in history if s.status == StepStatus.WAITING), None)
    definition, labels = engine.definition_of(instance), engine.labels_of(instance)
    decides = _may_decide(user, instance, waiting)
    is_hr, is_mine = user.has_any_role(Role.HR), instance.requester_id == user.id
    document = repo.document_of_instance(db, instance.id) if is_hr or is_mine else None
    return InstanceDetail(
        **_summary(instance, waiting), started_by=instance.started_by,
        fields=[FieldValue(label=f.label, value=labels[f.name]) for f in definition.fields if f.name in labels],
        history=[HistoryEntry(id=s.id, title=s.title, kind=s.kind, status=s.status, who=_waiting_for(s),
                              escalated=s.escalated, due_at=s.due_at, decided_by_name=s.decided_by_name,
                              comment=s.comment, created_at=s.created_at, finished_at=s.finished_at) for s in history],
        error=instance.error if is_hr or is_mine else None,
        step_id=waiting.id if decides else None, approve_label=_approve_label(instance, waiting) if decides else None,
        can_cancel=_can_cancel(user, instance), can_retry=is_hr and instance.status == InstanceStatus.FAILED,
        document_id=document.id if document and document.storage_key else None)


# ---------- Deciding ----------

def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise Conflict(CHANGED_MEANWHILE) from None


def decide(db: Session, user, step_id: int, approve: bool, comment: str | None) -> InstanceDetail:
    entry = repo.get_step(db, step_id)
    if entry is None:
        raise NotFound("Workflow not found")
    instance, _ = _visible(db, user, entry.instance_id)
    if entry.status != StepStatus.WAITING or instance.status != InstanceStatus.RUNNING:
        raise Conflict("This step has already been decided")
    if not _may_decide(user, instance, entry):
        raise PermissionDenied("You are not asked to decide on this step")
    if not approve and not comment:
        raise ValidationFailed("Please explain why you reject this")
    step = engine.definition_of(instance).step(entry.step_key)
    entry.status = StepStatus.APPROVED if approve else StepStatus.REJECTED
    entry.decided_by_id, entry.decided_by_name, entry.comment = user.id, person_name(db, user), comment
    entry.finished_at = engine.utcnow()
    engine.record(db, f"step_{entry.status}", user, instance, entry.step_key)
    engine.move(db, instance, step.next if approve else step.on_reject, user)
    _commit(db)  # the decision is saved, whatever happens in the next steps
    engine.run(db, instance.id)
    return detail(db, user, instance.id)


def _can_cancel(user, instance: WorkflowInstance) -> bool:
    return instance.status in (InstanceStatus.RUNNING, InstanceStatus.FAILED) and (
        instance.requester_id == user.id or user.has_any_role(Role.HR))


def cancel(db: Session, user, instance_id: int) -> InstanceDetail:
    """Stops a workflow. What its steps have already done in other modules stays."""
    instance, history = _visible(db, user, instance_id)
    if instance.status not in (InstanceStatus.RUNNING, InstanceStatus.FAILED):
        raise Conflict("This workflow has already ended")
    if not _can_cancel(user, instance):
        raise PermissionDenied("Only the requester or HR can cancel a workflow")
    for entry in history:
        if entry.status == StepStatus.WAITING:
            entry.status, entry.finished_at = StepStatus.CANCELLED, engine.utcnow()
    engine.finish(db, instance, InstanceStatus.CANCELLED, user)
    _commit(db)
    return detail(db, user, instance.id)


def retry(db: Session, user, instance_id: int) -> InstanceDetail:
    """HR tries a failed step again, e.g. after a position got an open seat."""
    instance, _ = _visible(db, user, instance_id)
    if not user.has_any_role(Role.HR):
        raise PermissionDenied("Only HR can continue a failed workflow")
    if instance.status != InstanceStatus.FAILED:
        raise Conflict("Only a failed workflow can be continued")
    instance.status = InstanceStatus.RUNNING
    engine.record(db, "retried", user, instance, instance.current_step)
    engine.move(db, instance, instance.current_step, user)
    _commit(db)
    engine.run(db, instance.id)
    return detail(db, user, instance.id)
