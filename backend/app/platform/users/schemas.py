from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.platform.roles import Role

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
# bcrypt only uses the first 72 bytes of a password.
Password = Field(min_length=8, max_length=72)


def normalize_email(value: str) -> str:
    return value.strip().lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    is_active: bool
    roles: list[str] = Field(validation_alias="role_names")
    created_at: datetime


class UserCreate(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Password
    roles: list[Role] = Field(min_length=1)

    _normalize = field_validator("email")(normalize_email)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    roles: list[Role] | None = Field(default=None, min_length=1)


class PasswordReset(BaseModel):
    new_password: str = Password
