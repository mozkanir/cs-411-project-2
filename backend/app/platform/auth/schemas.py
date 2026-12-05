from pydantic import BaseModel, Field, field_validator

from app.platform.users.schemas import EMAIL_PATTERN, Password, normalize_email


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=72)

    _normalize = field_validator("email")(normalize_email)


class RegisterRequest(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Password

    _normalize = field_validator("email")(normalize_email)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=72)
    new_password: str = Password
