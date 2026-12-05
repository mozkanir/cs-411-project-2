from pydantic import BaseModel, ConfigDict, Field, field_validator

CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]{1,19}$"


def _upper(value: str | None) -> str | None:
    return value.strip().upper() if isinstance(value, str) else value


def _strip(value: str | None) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# ---------- Departments ----------

class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(pattern=CODE_PATTERN, description="Short code, e.g. ENG")
    description: str | None = Field(default=None, max_length=2000)
    parent_id: int | None = None

    _code = field_validator("code", mode="before")(_upper)
    _name = field_validator("name", "description", mode="before")(_strip)


class DepartmentUpdate(BaseModel):
    """Only the fields that are sent are changed; send ``parent_id: null`` to make it a top-level department."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    code: str | None = Field(default=None, pattern=CODE_PATTERN)
    description: str | None = Field(default=None, max_length=2000)
    parent_id: int | None = None

    _code = field_validator("code", mode="before")(_upper)
    _name = field_validator("name", "description", mode="before")(_strip)


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    code: str
    description: str | None
    parent_id: int | None


class DepartmentNode(DepartmentOut):
    """A department in the organization chart, with its sub-departments."""

    position_count: int
    planned_headcount: int
    actual_headcount: int
    children: list["DepartmentNode"] = []


# ---------- Positions ----------

class PositionCreate(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    department_id: int
    grade: str | None = Field(default=None, max_length=40)
    planned_headcount: int = Field(default=1, ge=1, le=10000)
    description: str | None = Field(default=None, max_length=2000)

    _strip = field_validator("title", "grade", "description", mode="before")(_strip)


class PositionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=120)
    department_id: int | None = None
    grade: str | None = Field(default=None, max_length=40)
    planned_headcount: int | None = Field(default=None, ge=1, le=10000)
    description: str | None = Field(default=None, max_length=2000)

    _strip = field_validator("title", "grade", "description", mode="before")(_strip)


class PositionOut(BaseModel):
    id: int
    title: str
    department_id: int
    department_name: str
    grade: str | None
    description: str | None
    planned_headcount: int
    actual_headcount: int
    vacant: int


# ---------- Headcount ----------

class DepartmentHeadcount(BaseModel):
    department_id: int
    name: str
    code: str
    planned: int
    actual: int
    vacant: int


class HeadcountReport(BaseModel):
    planned: int
    actual: int
    vacant: int
    departments: list[DepartmentHeadcount]
    vacancies: list[PositionOut]
