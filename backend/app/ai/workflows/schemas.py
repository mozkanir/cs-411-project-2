from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.ai.workflows.definitions import FormField
from app.ai.workflows.models import DocumentStatus, InstanceStatus, StepStatus


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Definitions (FR-AI-08) ----------

class StepOut(BaseModel):
    id: str
    title: str
    type: str
    who: str | None = None        # who decides or is told
    timeout: str | None = None
    escalate_to: str | None = None


class WorkflowOut(BaseModel):
    key: str
    name: str
    description: str
    fields: list[FormField]
    steps: list[StepOut]
    can_start: bool


class DefinitionFile(BaseModel):
    filename: str
    source: str
    errors: list[str]
    workflow: WorkflowOut | None
    events: list[str]


class DefinitionText(BaseModel):
    source: str = Field(min_length=1, max_length=50_000)


class DefinitionCheck(BaseModel):
    valid: bool
    errors: list[str]
    workflow: WorkflowOut | None


# ---------- Running workflows ----------

class StartWorkflow(BaseModel):
    workflow: str = Field(max_length=40)
    data: dict[str, Any] = Field({}, max_length=40)


class Decision(BaseModel):
    comment: str | None = Field(default=None, max_length=1000, description="Required when rejecting")

    _strip = field_validator("comment", mode="before")(_strip)


class InstanceOut(BaseModel):
    id: int
    workflow_key: str
    workflow_name: str
    summary: str | None         # the first short answers of the form, e.g. "Monitor · 27 inch"
    requester_name: str
    status: InstanceStatus
    step_title: str | None      # the step it waits for
    waiting_for: str | None     # a person or a role
    due_at: datetime | None
    escalated: bool
    created_at: datetime
    finished_at: datetime | None


class InboxItem(InstanceOut):
    step_id: int
    approve_label: str


class FieldValue(BaseModel):
    label: str
    value: str


class HistoryEntry(BaseModel):
    id: int
    title: str
    kind: str
    status: StepStatus
    who: str | None
    escalated: bool
    due_at: datetime | None
    decided_by_name: str | None
    comment: str | None
    created_at: datetime
    finished_at: datetime | None


class InstanceDetail(InstanceOut):
    started_by: str
    fields: list[FieldValue]
    history: list[HistoryEntry]
    error: str | None
    step_id: int | None         # set when the viewer can decide now
    approve_label: str | None
    can_cancel: bool
    can_retry: bool
    document_id: int | None     # the uploaded document, for its owner and HR


# ---------- Documents (FR-AI-13) ----------

class SickNoteFields(BaseModel):
    """What may be read from a medical report. There is no field for a diagnosis (NFR-PRV-12)."""

    start_date: date | None = None
    end_date: date | None = None
    rest_days: int | None = Field(None, ge=1, le=365)
    issuer: str | None = Field(None, max_length=150)

    _strip = field_validator("issuer", mode="before")(_strip)

    @model_validator(mode="after")
    def _complete(self):
        if self.start_date and self.rest_days and not self.end_date:
            self.end_date = self.start_date + timedelta(days=self.rest_days - 1)
        if self.start_date and self.end_date and self.end_date < self.start_date:
            self.end_date = None  # the person fills it in
        return self


class SickNoteIn(BaseModel):
    """What the owner of the document confirms."""

    start_date: date
    end_date: date
    issuer: str | None = Field(None, max_length=150)

    _strip = field_validator("issuer", mode="before")(_strip)

    @model_validator(mode="after")
    def _order(self):
        if self.end_date < self.start_date:
            raise ValueError("The last day must be on or after the first day")
        return self


class DocumentOut(BaseModel):
    id: int
    kind: str
    filename: str
    status: DocumentStatus
    extracted: SickNoteFields
    verified: SickNoteIn | None
    offline: bool
    has_file: bool
    instance_id: int | None
    created_at: datetime
