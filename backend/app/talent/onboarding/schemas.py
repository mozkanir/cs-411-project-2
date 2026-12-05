from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.talent.onboarding.models import ChecklistKind, Responsible


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class TemplateTaskIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    responsible: Responsible
    due_offset_days: int = Field(default=0, ge=-60, le=180, description="Days after (+) or before (−) the start date")

    _strip = field_validator("title", mode="before")(_strip)


class TemplateIn(BaseModel):
    kind: ChecklistKind
    name: str = Field(min_length=3, max_length=120)
    department_id: int | None = Field(default=None, description="Empty: the default template for every department")
    is_active: bool = True
    tasks: list[TemplateTaskIn] = Field(min_length=1, max_length=50)

    _strip = field_validator("name", mode="before")(_strip)


class TemplateTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    responsible: Responsible
    due_offset_days: int


class TemplateOut(BaseModel):
    id: int
    kind: ChecklistKind
    name: str
    department_id: int | None
    department_name: str | None
    is_active: bool
    tasks: list[TemplateTaskOut]


class ChecklistCreate(BaseModel):
    employee_id: int
    kind: ChecklistKind
    start_date: date | None = Field(default=None, description="Default: the hire or termination date")


class TaskOut(BaseModel):
    id: int
    checklist_id: int
    employee_name: str
    kind: ChecklistKind
    title: str
    responsible: Responsible
    assignee_name: str | None
    due_date: date
    overdue: bool
    completed_at: datetime | None
    completed_by_name: str | None
    can_complete: bool


class ChecklistOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    department_name: str | None
    kind: ChecklistKind
    template_name: str
    start_date: date
    completed_at: datetime | None
    done: int
    total: int
    overdue: int
    progress: int  # percent


class ChecklistDetail(ChecklistOut):
    tasks: list[TaskOut]


class OnboardingSummary(BaseModel):
    open_onboarding: int
    open_offboarding: int
    overdue_tasks: int
