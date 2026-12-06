from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core_hr.leave.models import LeaveStatus


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Leave types ----------

class LeaveTypeCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,19}$")
    name: str = Field(min_length=2, max_length=80)
    annual_days: int = Field(ge=0, le=365, description="Yearly entitlement in working days")
    paid: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _upper(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class LeaveTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    annual_days: int | None = Field(default=None, ge=0, le=365)
    paid: bool | None = None
    is_active: bool | None = None


class LeaveTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    annual_days: int
    paid: bool
    is_active: bool


class LeaveBalance(BaseModel):
    leave_type_id: int
    code: str
    name: str
    paid: bool
    entitlement: int
    used: int
    pending: int
    available: int | None = Field(description="None when the leave type has no limit (unpaid leave)")


# ---------- Requests ----------

class LeaveRequestCreate(BaseModel):
    leave_type_id: int
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=1000)

    _reason = field_validator("reason", mode="before")(_strip)

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise ValueError("The end date must be on or after the start date")
        if self.start_date.year != self.end_date.year:
            raise ValueError("A request cannot span two years; split it into two requests")
        return self


class LeaveDecision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)

    _note = field_validator("note", mode="before")(_strip)


class LeaveRequestOut(BaseModel):
    id: int
    employee_id: int
    employee_name: str
    leave_type_id: int
    leave_type_name: str
    paid: bool
    start_date: date
    end_date: date
    days: int
    reason: str | None
    status: LeaveStatus
    decided_by_name: str | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime
    can_decide: bool = False
    can_cancel: bool = False


class LeavePeriod(BaseModel):
    """An approved leave of one employee, without the reason (Module 3 analytics)."""

    employee_id: int
    leave_type_code: str
    paid: bool
    start_date: date
    end_date: date
