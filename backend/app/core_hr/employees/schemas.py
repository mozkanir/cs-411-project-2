from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core_hr.employees.models import ContractType, EmploymentStatus, QualificationKind
from app.platform.users.schemas import EMAIL_PATTERN, normalize_email

IBAN_PATTERN = r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{10,30}$"
NATIONAL_ID_PATTERN = r"^[A-Za-z0-9]{5,20}$"
PHONE_PATTERN = r"^\+?[0-9 ()-]{7,20}$"


def _strip(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _compact_upper(value):
    """IBANs are often typed with spaces: ``tr12 0006 ...`` -> ``TR120006...``."""
    if isinstance(value, str):
        value = value.replace(" ", "").upper()
        return value or None
    return value


# ---------- Employee profile ----------

class PersonalFields(BaseModel):
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)
    address: str | None = Field(default=None, max_length=500)
    birth_date: date | None = None
    national_id: str | None = Field(default=None, pattern=NATIONAL_ID_PATTERN)
    iban: str | None = Field(default=None, pattern=IBAN_PATTERN)

    _strip = field_validator("phone", "address", "national_id", mode="before")(_strip)
    _iban = field_validator("iban", mode="before")(_compact_upper)

    @field_validator("birth_date")
    @classmethod
    def _birth_in_past(cls, value):
        if value and value >= date.today():
            raise ValueError("Birth date must be in the past")
        return value


class EmployeeCreate(PersonalFields):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: str = Field(pattern=EMAIL_PATTERN, max_length=255, description="Work email; also the sign-in email")
    position_id: int = Field(description="The department is taken from the position")
    manager_id: int | None = None
    hire_date: date

    _names = field_validator("first_name", "last_name", mode="before")(_strip)
    _email = field_validator("email")(normalize_email)


class EmployeeUpdate(PersonalFields):
    """Only the fields that are sent are changed. A new position or manager is recorded in the job history."""

    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    position_id: int | None = None
    manager_id: int | None = None
    change_date: date | None = Field(default=None, description="Effective date of a position change; default today")

    _names = field_validator("first_name", "last_name", mode="before")(_strip)


class SelfUpdate(BaseModel):
    """The personal fields employees may change themselves (FR-CORE-13). Only the fields sent are changed."""

    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)
    address: str | None = Field(default=None, max_length=500)
    iban: str | None = Field(default=None, pattern=IBAN_PATTERN)

    _strip = field_validator("phone", "address", mode="before")(_strip)
    _iban = field_validator("iban", mode="before")(_compact_upper)


class Termination(BaseModel):
    termination_date: date
    reason: str = Field(min_length=2, max_length=500)


class EmployeeSummary(BaseModel):
    """A row in the employee list."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_no: str | None
    full_name: str
    email: str
    department_id: int
    department_name: str
    position_id: int
    position_title: str
    manager_id: int | None
    manager_name: str | None
    hire_date: date
    status: EmploymentStatus


class EmployeeOut(EmployeeSummary):
    """A full profile. National ID and IBAN are masked here (NFR-PRV-03); see ``SensitiveData``."""

    user_id: int
    first_name: str
    last_name: str
    phone: str | None
    address: str | None
    birth_date: date | None
    national_id_masked: str | None
    iban_masked: str | None
    termination_date: date | None
    termination_reason: str | None
    direct_reports: int


class EmployeeCreated(BaseModel):
    employee: EmployeeOut
    account_created: bool
    temporary_password: str | None = Field(description="Shown once, when a new sign-in account was created")


class SensitiveData(BaseModel):
    national_id: str | None
    iban: str | None


class PersonNode(BaseModel):
    """A node of the people organization chart (FR-CORE-05)."""

    id: int
    full_name: str
    position_title: str
    department_name: str
    reports: list["PersonNode"] = []


class PersonRef(BaseModel):
    """Who a person is, without contact or sensitive data (Module 3 lists)."""

    id: int
    full_name: str
    employee_no: str | None
    position_title: str
    department_name: str
    user_id: int
    manager_id: int | None


class WorkforceRecord(BaseModel):
    """The employment facts of one person, without contact or sensitive data (Module 3 analytics)."""

    id: int
    department_id: int
    position_id: int
    manager_id: int | None
    hire_date: date
    termination_date: date | None
    termination_reason: str | None
    birth_date: date | None
    status: EmploymentStatus


# ---------- Contracts & job history ----------

class ContractCreate(BaseModel):
    contract_type: ContractType
    start_date: date
    end_date: date | None = None
    salary: Decimal = Field(gt=0, max_digits=12, decimal_places=2, description="Monthly gross salary")

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("The end date must be after the start date")
        if self.contract_type == ContractType.FIXED_TERM and not self.end_date:
            raise ValueError("A fixed-term contract needs an end date")
        return self


class ContractOut(BaseModel):
    id: int
    contract_type: ContractType
    start_date: date
    end_date: date | None
    salary: Decimal
    is_current: bool


class JobHistoryOut(BaseModel):
    id: int
    department_id: int
    department_name: str
    position_id: int
    position_title: str
    manager_id: int | None
    manager_name: str | None
    start_date: date
    end_date: date | None
    reason: str


# ---------- Qualifications & documents ----------

class QualificationCreate(BaseModel):
    kind: QualificationKind
    title: str = Field(min_length=2, max_length=200)
    institution: str | None = Field(default=None, max_length=200)
    obtained_on: date | None = None
    expires_on: date | None = None

    _strip = field_validator("title", "institution", mode="before")(_strip)

    @model_validator(mode="after")
    def _dates(self):
        if self.obtained_on and self.expires_on and self.expires_on < self.obtained_on:
            raise ValueError("The expiry date must be after the date obtained")
        return self


class QualificationOut(QualificationCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    category: str
    filename: str
    content_type: str
    size: int
    created_at: datetime
