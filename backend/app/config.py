"""Application configuration (AD-7, NFR-MOD-01).

Business rules such as working hours, leave types and tax rates are read from
``config.yaml``. Every setting has a default, and all values are validated at
startup so that an invalid configuration fails fast instead of producing wrong
results later.
"""

import os
from functools import lru_cache
from pathlib import Path

import yaml
from fastapi import Request
from pydantic import BaseModel, Field, field_validator

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BACKEND_DIR / "config.yaml"

ENV_OVERRIDES = {
    "HRM_SECRET_KEY": "secret_key",
    "HRM_ENCRYPTION_KEY": "encryption_key",
    "HRM_ADMIN_PASSWORD": "bootstrap_admin_password",
}


class AppConfig(BaseModel):
    name: str = "HRM System"
    database_url: str = "sqlite:///./hrm.db"
    frontend_dir: str = "../frontend"
    token_expire_minutes: int = Field(default=60, gt=0)
    uploads_dir: str = "./uploads"
    max_upload_mb: int = Field(default=10, gt=0, le=100)


class SecurityConfig(BaseModel):
    """Security settings. Secrets are read from environment variables in production."""

    # Development defaults only; override with HRM_SECRET_KEY / HRM_ENCRYPTION_KEY.
    secret_key: str = Field(default="dev-only-secret-key-change-me-in-production-0123456789", min_length=32)
    encryption_key: str | None = None  # Fernet key; derived from secret_key when empty
    cookie_secure: bool = False  # set to true when served over HTTPS
    bcrypt_rounds: int = Field(default=12, ge=4, le=16)
    bootstrap_admin_email: str = "admin@hrm.local"
    bootstrap_admin_password: str = Field(default="admin12345", min_length=8)


class WorkingTimeConfig(BaseModel):
    standard_hours_per_day: float = Field(default=8, gt=0, le=24)


class LeaveTypeConfig(BaseModel):
    code: str
    name: str
    annual_days: int = Field(ge=0)
    paid: bool = True


def _default_leave_types() -> list[LeaveTypeConfig]:
    return [
        LeaveTypeConfig(code="ANNUAL", name="Annual Leave", annual_days=14, paid=True),
        LeaveTypeConfig(code="SICK", name="Sick Leave", annual_days=10, paid=True),
        LeaveTypeConfig(code="UNPAID", name="Unpaid Leave", annual_days=0, paid=False),
    ]


class PayrollConfig(BaseModel):
    income_tax_rate: float = Field(default=0.15, ge=0, lt=1)
    social_security_rate: float = Field(default=0.14, ge=0, lt=1)
    overtime_multiplier: float = Field(default=1.5, ge=1)


class TalentConfig(BaseModel):
    """Rules of Module 2 – Talent Acquisition & Development (NFR-MOD-02)."""

    # Open stages of the recruitment pipeline, in order. "hired" and "rejected" are the final
    # stages and are always added; an application can only move forward (AD-14).
    pipeline_stages: list[str] = Field(default_factory=lambda: ["applied", "screening", "interview", "offer"])
    scorecard_criteria: list[str] = Field(
        default_factory=lambda: ["Technical skills", "Communication", "Problem solving", "Team fit"])
    max_cv_mb: int = Field(default=5, gt=0, le=50)
    candidate_retention_months: int = Field(default=12, gt=0)
    feedback_anonymity_threshold: int = Field(default=3, ge=1)
    high_potential_min_rating: int = Field(default=4, ge=1, le=5)

    @field_validator("pipeline_stages")
    @classmethod
    def _valid_stages(cls, stages):
        if len(stages) < 2 or stages[0] != "applied":
            raise ValueError('the pipeline needs at least two stages and must start with "applied"')
        if len(set(stages)) != len(stages) or {"hired", "rejected"} & set(stages):
            raise ValueError('stages must be unique; "hired" and "rejected" are added automatically')
        return stages

    @field_validator("scorecard_criteria")
    @classmethod
    def _criteria(cls, criteria):
        if not criteria:
            raise ValueError("at least one scorecard criterion is needed")
        return criteria


class AnalyticsTargets(BaseModel):
    """Targets of the HR analytics dashboard (FR-ANL-08). An indicator above its target is flagged."""

    turnover_rate: float = Field(default=15.0, gt=0)          # % per year, rolling 12 months
    absenteeism_rate: float = Field(default=3.5, gt=0)        # % of expected working days, per month
    vacancy_rate: float = Field(default=8.0, gt=0)            # % of planned seats that are empty
    time_to_hire_days: float = Field(default=30, gt=0)        # application to hire, average
    overtime_hours_per_employee: float = Field(default=8, gt=0)  # per month


class AnalyticsConfig(BaseModel):
    """Rules of Module 3 – People Analytics (NFR-MOD-03)."""

    trend_months: int = Field(default=12, ge=3, le=24)
    # Figures about absence, pay and performance are hidden for smaller groups (NFR-PRV-08).
    min_group_size: int = Field(default=5, ge=1)
    # Leave types (codes) that count as absence; other approved leave is planned time off.
    absence_leave_codes: list[str] = Field(default_factory=lambda: ["SICK"])
    targets: AnalyticsTargets = AnalyticsTargets()


class Settings(BaseModel):
    app: AppConfig = AppConfig()
    security: SecurityConfig = SecurityConfig()
    working_time: WorkingTimeConfig = WorkingTimeConfig()
    leave_types: list[LeaveTypeConfig] = Field(default_factory=_default_leave_types)
    payroll: PayrollConfig = PayrollConfig()
    talent: TalentConfig = TalentConfig()
    analytics: AnalyticsConfig = AnalyticsConfig()

    @property
    def frontend_path(self) -> Path:
        return (BACKEND_DIR / self.app.frontend_dir).resolve()

    @property
    def uploads_path(self) -> Path:
        return (BACKEND_DIR / self.app.uploads_dir).resolve()


def load_settings(path: Path | None = None) -> Settings:
    """Load settings from a YAML file; missing keys fall back to defaults."""
    path = path or DEFAULT_CONFIG_PATH
    data = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    # Secrets never live in the config file: they come from the environment.
    security = data.setdefault("security", {}) or {}
    data["security"] = security
    for env_name, key in ENV_OVERRIDES.items():
        if os.environ.get(env_name):
            security[key] = os.environ[env_name]

    return Settings.model_validate(data)


@lru_cache
def get_settings() -> Settings:
    return load_settings()


def get_app_settings(request: Request) -> Settings:
    """FastAPI dependency: the settings the running application was created with."""
    return request.app.state.settings
