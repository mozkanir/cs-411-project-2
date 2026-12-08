"""The workflow engine: a state machine whose complete state is in the database (FR-AI-09…12, AD-31).

``run`` moves a workflow forward until it has to wait for a person or a time, or until it ends. It is called
after a person did something, and by the ticker for everything that became due (``wake_at``).

Reliability (NFR-REL-06):

- Every step is one transaction: the history entry, the audit entry, the notifications and the new position of
  the workflow are saved together or not at all.
- An action step calls a service of another module, which commits. The engine writes "this step is done" into the
  same session *before* the call, so the step and its effect are one commit. After a crash either both or none
  exist, and the step is never performed twice.
- Two transactions that move the same workflow cannot both commit (version column of the instance).
- An instance only waits with a reason that is stored: a waiting entry, or ``wake_at``. After a restart the ticker
  continues all of them.
"""

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.ai.names import person_name
from app.ai.workflows import repository as repo
from app.ai.workflows.actions import ACTIONS, ActionContext
from app.ai.workflows.definitions import (
    COMPLETED,
    ENDS,
    ActionStep,
    ApprovalStep,
    ConditionStep,
    Constant,
    NotifyStep,
    TimerStep,
    WorkflowDefinition,
    duration,
    fill,
)
from app.ai.workflows.models import InstanceStatus, StepStatus, WorkflowInstance, WorkflowStep
from app.core_hr.employees import service as employees
from app.database import utcnow
from app.errors import DomainError, PermissionDenied
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.platform.users import service as users

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # of a step that fails for a technical reason


# ---------- State ----------

def definition_of(instance: WorkflowInstance) -> WorkflowDefinition:
    return WorkflowDefinition.model_validate_json(instance.definition)


def values_of(instance: WorkflowInstance) -> dict[str, Any]:
    return json.loads(instance.data)["values"]


def labels_of(instance: WorkflowInstance) -> dict[str, str]:
    return json.loads(instance.data)["labels"]


def record(db: Session, what: str, actor, instance: WorkflowInstance, step_id: str | None = None) -> None:
    """Every transition is audited, with the workflow and the step but without what people entered (FR-AI-12)."""
    audit.record(db, f"workflow.{what}", actor, "workflow", instance.id,
                 instance.workflow_key + (f": {step_id}" if step_id else ""),
                 actor_email=None if actor else "system")


def create(db: Session, definition: WorkflowDefinition, requester, values: dict[str, Any], labels: dict[str, str],
           started_by: str = "manual", actor=None) -> WorkflowInstance:
    """Add a workflow to the caller's transaction. Nothing is performed yet: ``run`` does that after the commit, so
    an event handler never runs steps inside the publisher's transaction (AD-9)."""
    now = utcnow()
    instance = repo.add(db, WorkflowInstance(
        workflow_key=definition.key, workflow_name=definition.name,
        definition=definition.model_dump_json(by_alias=True, exclude_none=True),
        requester_id=requester.id, requester_name=person_name(db, requester),
        data=json.dumps({"values": values, "labels": labels}, ensure_ascii=False), started_by=started_by,
        status=InstanceStatus.RUNNING, current_step=definition.steps[0].id, wake_at=now, changed_at=now, attempts=0))
    record(db, "started", actor, instance)
    return instance


def move(db: Session, instance: WorkflowInstance, target: str, actor=None) -> None:
    """Go to another step or to an end."""
    instance.changed_at, instance.attempts, instance.error = utcnow(), 0, None
    if target in ENDS:
        finish(db, instance, InstanceStatus.COMPLETED if target == COMPLETED else InstanceStatus.REJECTED, actor)
    else:
        instance.current_step, instance.wake_at = target, utcnow()


def finish(db: Session, instance: WorkflowInstance, status: InstanceStatus, actor=None) -> None:
    instance.status, instance.wake_at = status, None
    instance.changed_at = instance.finished_at = utcnow()
    record(db, status, actor, instance)
    bus.publish("workflow.finished", db=db, instance_id=instance.id, workflow_name=instance.workflow_name,
                status=str(status), requester_user_id=instance.requester_id,
                actor_user_id=actor.id if actor else None)


def _entry(instance: WorkflowInstance, step, status: StepStatus, **values) -> WorkflowStep:
    finished = None if status == StepStatus.WAITING else utcnow()
    return WorkflowStep(instance_id=instance.id, step_key=step.id, kind=step.type, title=step.title, status=status,
                        finished_at=finished, **values)


# ---------- Who is asked ----------

def _people(db: Session, instance: WorkflowInstance, person: str) -> tuple[list[int], int | None, str | None]:
    """(user ids to notify, user id or None, role or None) for ``requester_manager``, ``role:…`` or ``field:…``.
    Only active accounts; nobody is found when the person left or there is no manager."""
    if person == "requester":
        return [instance.requester_id], instance.requester_id, None
    kind, _, name = person.partition(":")
    if kind == "role":
        ids = [i for i in users.active_ids_with_role(db, name) if i != instance.requester_id]
        return ids, None, name
    if person == "requester_manager":
        me = employees.viewer_record(db, users.get(db, instance.requester_id))
        employee_id = me.manager_id if me else None
    else:
        employee_id = values_of(instance).get(name)
    employee = employees.get(db, employee_id) if employee_id else None
    if employee is None or not employee.is_active or employee.user_id == instance.requester_id \
            or not users.get(db, employee.user_id).is_active:
        return [], None, None
    return [employee.user_id], employee.user_id, None


def _ask(db: Session, instance: WorkflowInstance, step: ApprovalStep, escalated: bool = False) -> None:
    """Ask for a decision. When the person is missing, the escalation and then HR take their place."""
    asked = [step.escalate_to] if escalated else [step.approver, step.escalate_to]
    for person in [*filter(None, asked), f"role:{Role.HR}"]:
        ids, user_id, role = _people(db, instance, person)
        if ids:
            break
    # A step escalates once; after that it stays in the inbox of the second person without a deadline.
    due = utcnow() + duration(step.timeout) if step.timeout and not escalated else None
    repo.add(db, _entry(instance, step, StepStatus.WAITING, assignee_user_id=user_id, assignee_role=role, due_at=due,
                        assignee_name=person_name(db, users.get(db, user_id)) if user_id else None,
                        escalated=escalated))
    instance.wake_at, instance.changed_at = due, utcnow()
    record(db, "escalated" if escalated else "waiting", None, instance, step.id)
    bus.publish("workflow.step_assigned", db=db, instance_id=instance.id, workflow_name=instance.workflow_name,
                step_title=step.title, requester_name=instance.requester_name, user_ids=ids, escalated=escalated)


# ---------- Steps ----------

def _matches(step: ConditionStep, value: Any) -> bool:
    if step.operator == "in":
        return value in step.value
    if step.operator == "not_equals":
        return value != step.value
    if step.operator == "equals":
        return value == step.value
    if value is None:
        return False
    return value > step.value if step.operator == "greater_than" else value < step.value


def _wake_time(step: TimerStep, instance: WorkflowInstance) -> datetime:
    if step.wait:
        return utcnow() + duration(step.wait)
    day = values_of(instance).get(step.until)
    # The start of that day on this server, the same clock as ``date.today()`` in the other modules.
    return datetime.combine(date.fromisoformat(day), datetime.min.time()).astimezone() if day else utcnow()


def _actor(db: Session, instance: WorkflowInstance, step: ActionStep):
    """The person who performs an action: checked when it happens, because accounts and roles change."""
    if step.run_as is None:
        actor = users.get(db, instance.requester_id)
    else:
        decided = [s for s in repo.steps(db, instance.id)
                   if s.step_key == step.run_as and s.status == StepStatus.APPROVED]
        if not decided:
            raise PermissionDenied("Nobody has approved this action")
        actor = users.get(db, decided[-1].decided_by_id)
    role = ACTIONS[step.action].role
    if not actor.is_active or (role and not actor.has_any_role(role)):
        raise PermissionDenied(f"{person_name(db, actor)} may no longer perform this action")
    return actor


def _perform(db: Session, instance: WorkflowInstance, step: ActionStep) -> None:
    """Run an action together with "this step is done" in one commit. A refusal by the other module undoes both."""
    try:
        actor = _actor(db, instance, step)
        values = values_of(instance)
        arguments = {name: source.value if isinstance(source, Constant) else values.get(source)
                     for name, source in step.arguments.items()}
        entry = _entry(instance, step, StepStatus.DONE, decided_by_id=actor.id,
                       decided_by_name=person_name(db, actor))
        db.add(entry)
        record(db, "action", actor, instance, step.id)
        move(db, instance, step.next)
        db.flush()  # a second engine working on the same instance is stopped here, before the action
        context = ActionContext(db, actor, users.get(db, instance.requester_id))
        entry.comment = ACTIONS[step.action].run(context, arguments)
        db.commit()
    except DomainError as error:
        db.rollback()
        fail(db, instance, error.message)
        db.commit()


def fail(db: Session, instance: WorkflowInstance, message: str) -> None:
    step = definition_of(instance).step(instance.current_step)
    db.add(_entry(instance, step, StepStatus.FAILED, comment=message))
    instance.status, instance.error, instance.wake_at = InstanceStatus.FAILED, message, None
    instance.changed_at = utcnow()
    record(db, "failed", None, instance, step.id)
    bus.publish("workflow.failed", db=db, instance_id=instance.id, workflow_name=instance.workflow_name,
                requester_name=instance.requester_name, requester_user_id=instance.requester_id)


def _advance(db: Session, instance: WorkflowInstance) -> None:
    """Perform steps until the workflow waits or ends. Every round of the loop is one transaction."""
    definition = definition_of(instance)
    while instance.status == InstanceStatus.RUNNING:
        step = definition.step(instance.current_step)
        waiting = repo.waiting_step(db, instance.id)
        if waiting is not None:
            if waiting.due_at is None or waiting.due_at > utcnow():
                return
            waiting.finished_at = utcnow()
            if waiting.kind == "timer":
                waiting.status = StepStatus.DONE
                move(db, instance, step.next)
                record(db, "timer_ended", None, instance, step.id)
            else:
                waiting.status = StepStatus.ESCALATED
                db.flush()
                _ask(db, instance, step, escalated=True)
        elif isinstance(step, ApprovalStep):
            _ask(db, instance, step)
        elif isinstance(step, TimerStep):
            due = _wake_time(step, instance)
            db.add(_entry(instance, step, StepStatus.WAITING, due_at=due))
            instance.wake_at, instance.changed_at = due, utcnow()
            record(db, "timer_started", None, instance, step.id)
        elif isinstance(step, ConditionStep):
            yes = _matches(step, values_of(instance).get(step.field))
            db.add(_entry(instance, step, StepStatus.DONE, comment="Yes" if yes else "No"))
            record(db, "condition", None, instance, step.id)
            move(db, instance, step.then if yes else step.otherwise)
        elif isinstance(step, NotifyStep):
            ids, _, _ = _people(db, instance, step.to)
            names = {**labels_of(instance), "requester": instance.requester_name, "workflow": instance.workflow_name}
            db.add(_entry(instance, step, StepStatus.DONE))
            bus.publish("workflow.message", db=db, instance_id=instance.id, title=instance.workflow_name,
                        message=fill(step.message, names), user_ids=ids)
            record(db, "notified", None, instance, step.id)
            move(db, instance, step.next)
        else:
            _perform(db, instance, step)
            continue
        db.commit()


def run(db: Session, instance_id: int) -> None:
    """Move a workflow as far as it goes. Errors stay here: the caller's work is already saved."""
    try:
        instance = repo.get_instance(db, instance_id)
        if instance is not None:
            _advance(db, instance)
    except StaleDataError:
        db.rollback()  # someone else has just moved this workflow
    except Exception as error:
        log.exception("Workflow %s could not be continued", instance_id)
        db.rollback()
        _try_later(db, instance_id, type(error).__name__)


def _try_later(db: Session, instance_id: int, error: str) -> None:
    """A technical problem, e.g. a locked database: try again later, and give up after some attempts."""
    try:
        instance = repo.get_instance(db, instance_id)
        if instance is None or instance.status != InstanceStatus.RUNNING:
            return
        instance.attempts += 1
        if instance.attempts >= MAX_ATTEMPTS:
            fail(db, instance, f"A technical problem occurred ({error})")
        else:
            instance.wake_at = utcnow() + timedelta(minutes=instance.attempts)
        db.commit()
    except Exception:  # the ticker finds the workflow again, its wake-up time has not changed
        log.exception("Workflow %s could not be postponed", instance_id)
        db.rollback()


def run_due(db: Session, requester_id: int | None = None) -> int:
    """Continue everything that became due: timers, missed deadlines, new workflows started by events."""
    ids = repo.due_instance_ids(db, utcnow(), requester_id)
    for instance_id in ids:
        run(db, instance_id)
    return len(ids)
