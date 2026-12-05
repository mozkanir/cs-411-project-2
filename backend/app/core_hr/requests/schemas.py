from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core_hr.requests.models import RequestCategory, RequestStatus


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class HRRequestCreate(BaseModel):
    category: RequestCategory
    subject: str = Field(min_length=3, max_length=150)
    details: str | None = Field(default=None, max_length=2000)

    _strip = field_validator("subject", "details", mode="before")(_strip)


class Resolution(BaseModel):
    response: str | None = Field(default=None, max_length=2000, description="Required when rejecting")

    _strip = field_validator("response", mode="before")(_strip)


class HRRequestOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    employee_no: str
    category: RequestCategory
    subject: str
    details: str | None
    status: RequestStatus
    response: str | None
    handled_by_name: str | None
    handled_at: datetime | None
    created_at: datetime
    can_handle: bool
    can_cancel: bool
