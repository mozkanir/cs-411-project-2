"""Running workflows with their full history, and uploaded documents (FR-AI-09…13).

What people enter (form values, comments, fields of documents) is stored encrypted (NFR-PRV-15).
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.platform.privacy import EncryptedString


class InstanceStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    FAILED = "failed"  # an action was refused: HR can try again or cancel


class StepStatus(StrEnum):
    WAITING = "waiting"      # for a person or a time
    APPROVED = "approved"
    REJECTED = "rejected"
    ESCALATED = "escalated"  # not decided in time; the next entry shows who decides now
    DONE = "done"            # notify, action, condition, timer
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowInstance(Base):
    __tablename__ = "ai_workflow_instances"

    workflow_key: Mapped[str] = mapped_column(String(40), index=True)
    workflow_name: Mapped[str] = mapped_column(String(120))
    definition: Mapped[str] = mapped_column(Text)  # copy of the definition (JSON): a changed file never breaks it
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    requester_name: Mapped[str] = mapped_column(String(200))
    data: Mapped[str] = mapped_column(EncryptedString)  # form values and their readable form, as JSON
    started_by: Mapped[str] = mapped_column(String(60))  # "manual" or the event
    status: Mapped[str] = mapped_column(String(20), default=InstanceStatus.RUNNING, index=True)
    current_step: Mapped[str] = mapped_column(String(40))
    wake_at: Mapped[datetime | None] = mapped_column(index=True)  # when the engine has to look at it again
    attempts: Mapped[int] = mapped_column(default=0)  # failed tries of the current step
    error: Mapped[str | None] = mapped_column(EncryptedString)
    changed_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    # Optimistic lock: of two transactions that move the same workflow, only one can commit (NFR-REL-06).
    version: Mapped[int] = mapped_column(nullable=False)

    __mapper_args__ = {"version_id_col": version}


class WorkflowStep(Base):
    """One entry of the history. A step that was escalated has one entry per person asked."""

    __tablename__ = "ai_workflow_steps"
    __table_args__ = (Index("uq_ai_waiting_step", "instance_id", unique=True,
                            sqlite_where=text("status = 'waiting'"), postgresql_where=text("status = 'waiting'")),)

    instance_id: Mapped[int] = mapped_column(ForeignKey("ai_workflow_instances.id"), index=True)
    step_key: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), index=True)
    assignee_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    assignee_role: Mapped[str | None] = mapped_column(String(20))
    assignee_name: Mapped[str | None] = mapped_column(String(200))
    escalated: Mapped[bool] = mapped_column(default=False)  # this entry exists because of an escalation
    due_at: Mapped[datetime | None]
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by_name: Mapped[str | None] = mapped_column(String(200))
    comment: Mapped[str | None] = mapped_column(EncryptedString)  # of the person, or the result of an action
    finished_at: Mapped[datetime | None]


class DocumentStatus(StrEnum):
    TO_VERIFY = "to_verify"
    VERIFIED = "verified"


class IntakeDocument(Base):
    """An uploaded document whose fields the owner checks before a workflow starts (FR-AI-13)."""

    __tablename__ = "ai_intake_documents"

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    owner_name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(EncryptedString)
    storage_key: Mapped[str | None] = mapped_column(String(60))  # None: the file was deleted after the retention time
    media_type: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default=DocumentStatus.TO_VERIFY)
    extracted: Mapped[str] = mapped_column(EncryptedString)      # what was read from the document, as JSON
    verified: Mapped[str | None] = mapped_column(EncryptedString)  # what the owner confirmed, as JSON
    offline: Mapped[bool]                                        # read by the rules, not by a language model
    instance_id: Mapped[int | None] = mapped_column(ForeignKey("ai_workflow_instances.id"))
