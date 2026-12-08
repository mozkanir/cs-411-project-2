from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.ai.workflows.models import (
    DocumentStatus,
    InstanceStatus,
    IntakeDocument,
    StepStatus,
    WorkflowInstance,
    WorkflowStep,
)
from app.pagination import PageParams


def add(db: Session, entity):
    db.add(entity)
    db.flush()
    return entity


def delete(db: Session, entity) -> None:
    db.delete(entity)


# ---------- Instances ----------

def get_instance(db: Session, instance_id: int) -> WorkflowInstance | None:
    return db.get(WorkflowInstance, instance_id)


def instances(db: Session, params: PageParams, requester_id: int | None = None, status: str | None = None,
              workflow_key: str | None = None) -> tuple[list[WorkflowInstance], int]:
    stmt = select(WorkflowInstance)
    if requester_id is not None:
        stmt = stmt.where(WorkflowInstance.requester_id == requester_id)
    if status:
        stmt = stmt.where(WorkflowInstance.status == status)
    if workflow_key:
        stmt = stmt.where(WorkflowInstance.workflow_key == workflow_key)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(WorkflowInstance.id.desc()).offset(params.offset).limit(params.size))
    return list(items), total


def due_instance_ids(db: Session, now: datetime, requester_id: int | None = None, limit: int = 100) -> list[int]:
    stmt = select(WorkflowInstance.id).where(WorkflowInstance.status == InstanceStatus.RUNNING,
                                             WorkflowInstance.wake_at <= now)
    if requester_id is not None:
        stmt = stmt.where(WorkflowInstance.requester_id == requester_id)
    return list(db.scalars(stmt.order_by(WorkflowInstance.wake_at).limit(limit)))


# ---------- Steps ----------

def get_step(db: Session, step_id: int) -> WorkflowStep | None:
    return db.get(WorkflowStep, step_id)


def steps(db: Session, instance_id: int) -> list[WorkflowStep]:
    return list(db.scalars(select(WorkflowStep).where(WorkflowStep.instance_id == instance_id).order_by(WorkflowStep.id)))


def waiting_step(db: Session, instance_id: int) -> WorkflowStep | None:
    return db.scalar(select(WorkflowStep).where(WorkflowStep.instance_id == instance_id,
                                                WorkflowStep.status == StepStatus.WAITING))


def waiting_steps(db: Session, instance_ids: list[int]) -> dict[int, WorkflowStep]:
    rows = db.scalars(select(WorkflowStep).where(WorkflowStep.instance_id.in_(instance_ids),
                                                 WorkflowStep.status == StepStatus.WAITING))
    return {s.instance_id: s for s in rows}


def inbox(db: Session, user_id: int, roles: list[str]) -> list[tuple[WorkflowStep, WorkflowInstance]]:
    """Approvals that wait for a user, by name or by role; never on the user's own workflows."""
    stmt = select(WorkflowStep, WorkflowInstance).join(
        WorkflowInstance, WorkflowInstance.id == WorkflowStep.instance_id).where(
        WorkflowStep.status == StepStatus.WAITING, WorkflowStep.kind == "approval",
        WorkflowInstance.status == InstanceStatus.RUNNING, WorkflowInstance.requester_id != user_id,
        or_(WorkflowStep.assignee_user_id == user_id, WorkflowStep.assignee_role.in_(roles)))
    return [tuple(row) for row in db.execute(stmt.order_by(WorkflowStep.due_at.is_(None), WorkflowStep.due_at,
                                                           WorkflowStep.id).limit(200))]


# ---------- Documents ----------

def get_document(db: Session, document_id: int) -> IntakeDocument | None:
    return db.get(IntakeDocument, document_id)


def documents(db: Session, owner_id: int) -> list[IntakeDocument]:
    return list(db.scalars(select(IntakeDocument).where(IntakeDocument.owner_id == owner_id)
                           .order_by(IntakeDocument.id.desc()).limit(100)))


def document_of_instance(db: Session, instance_id: int) -> IntakeDocument | None:
    return db.scalar(select(IntakeDocument).where(IntakeDocument.instance_id == instance_id))


def claim_document(db: Session, document_id: int) -> bool:
    """Mark a document as verified; only one request can win, so a document starts one workflow."""
    result = db.execute(update(IntakeDocument).where(
        IntakeDocument.id == document_id, IntakeDocument.status == DocumentStatus.TO_VERIFY,
    ).values(status=DocumentStatus.VERIFIED).execution_options(synchronize_session=False))
    return result.rowcount == 1


def documents_with_old_files(db: Session, before: datetime) -> list[IntakeDocument]:
    """Files past the retention time, except those of workflows that are not finished yet."""
    open_ids = select(WorkflowInstance.id).where(
        WorkflowInstance.status.in_((InstanceStatus.RUNNING, InstanceStatus.FAILED)))
    return list(db.scalars(select(IntakeDocument).where(
        IntakeDocument.created_at < before, IntakeDocument.storage_key.is_not(None),
        or_(IntakeDocument.instance_id.is_(None), IntakeDocument.instance_id.not_in(open_ids))).limit(200)))
