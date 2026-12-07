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


class PlanningConfig(BaseModel):
    """Workforce planning and forecasting (feature 3.2.2, NFR-MOD-04)."""

    history_months: int = Field(default=12, ge=6, le=24)      # attrition, hiring pace, availability, bonuses
    horizon_months: int = Field(default=12, ge=6, le=24)      # default forecast horizon
    interval_z: float = Field(default=1.28, gt=0, le=3)       # headcount range: 1.28 = 80 % interval
    shrinkage_person_months: int = Field(default=60, ge=0)    # small departments lean on the company attrition rate
    hiring_pace_factor: float = Field(default=1.5, ge=1)      # warn when the needed pace exceeds the past pace this much
    cost_months: int = Field(default=3, ge=1, le=12)          # approved payroll months behind the cost per head


class AttritionConfig(BaseModel):
    """Employee retention and attrition prediction (feature 3.2.3, NFR-MOD-05)."""

    training_months: int = Field(default=12, ge=6, le=36)     # person-months the model learns from
    horizon_months: int = Field(default=12, ge=3, le=24)      # risk = probability of leaving within this period
    lookback_months: int = Field(default=3, ge=1, le=12)      # overtime and absence before a month
    # Exits the company decided (or that were planned); the model predicts the others, which retention can prevent.
    involuntary_reasons: list[str] = Field(default_factory=lambda: ["Dismissal", "End of contract", "Retirement"])
    high_risk: float = Field(default=0.35, gt=0, lt=1)        # probability within the horizon
    medium_risk: float = Field(default=0.18, gt=0, lt=1)
    regularization: float = Field(default=10.0, ge=0)         # L2 penalty on the standardized coefficients
    folds: int = Field(default=5, ge=2, le=10)                # cross-validation, grouped by person
    holdout_months: int = Field(default=3, ge=1, le=6)        # backtest: the last months are predicted unseen
    min_exits: int = Field(default=8, ge=3)                   # voluntary exits needed to train
    retrain_days: int = Field(default=35, ge=1)               # an older model is flagged as stale
    high_performer_rating: int = Field(default=4, ge=1, le=5)

    @field_validator("medium_risk")
    @classmethod
    def _bands(cls, value, info):
        if value >= info.data.get("high_risk", 1):
            raise ValueError("medium_risk must be below high_risk")
        return value


class SkillsConfig(BaseModel):
    """Skills and talent intelligence (feature 3.2.4, NFR-MOD-06)."""

    ready_now: int = Field(default=90, ge=50, le=100)         # readiness % from which a person is ready now for a role
    ready_soon: int = Field(default=70, ge=30, le=100)        # … ready after some development
    expert_level: int = Field(default=4, ge=2, le=5)          # level from which a person is an expert (bench, mentors)
    min_experts: int = Field(default=2, ge=1)                 # fewer experts in a needed competency = thin bench
    shortage_coverage: float = Field(default=75, gt=0, le=100)  # % of the people who need a skill reaching the level
    target_readiness: float = Field(default=85, gt=0, le=100)  # average role readiness the company aims for
    stale_months: int = Field(default=12, ge=1, le=60)        # an older assessment is flagged as out of date
    max_matches: int = Field(default=25, ge=5, le=200)        # people listed per role

    @field_validator("ready_soon")
    @classmethod
    def _bands(cls, value, info):
        if value >= info.data.get("ready_now", 101):
            raise ValueError("ready_soon must be below ready_now")
        return value


class ScenariosConfig(BaseModel):
    """Scenario analysis and decision support (feature 3.2.5, NFR-MOD-07)."""

    hiring_cost_months: float = Field(default=3.0, ge=0, le=24)    # recruiting, onboarding and ramp-up of a hire, in months of pay
    severance_months: float = Field(default=3.0, ge=0, le=36)      # severance of a layoff, in months of pay
    training_cost_per_person: float = Field(default=12000, ge=0)   # default cost of a participant (TRY)
    overtime_absorption: float = Field(default=0.5, ge=0, le=1)    # share of a capacity difference that shows up as overtime
    unfilled_revenue_share: float = Field(default=0.5, ge=0, le=1)  # revenue per employee lost for each missing person-month
    max_changes: int = Field(default=20, ge=1, le=100)             # changes per scenario
    sensitivity_attrition_pct: float = Field(default=25, gt=0, le=100)  # attrition ± this share in the sensitivity check
    sensitivity_growth_pts: float = Field(default=5, gt=0, le=50)       # revenue growth ± these points
    sensitivity_effect_pct: float = Field(default=50, gt=0, le=100)     # behavioural effects (attrition model) ± this share


class AnalyticsConfig(BaseModel):
    """Rules of Module 3 – People Analytics (NFR-MOD-03)."""

    trend_months: int = Field(default=12, ge=3, le=24)
    # Figures about absence, pay and performance are hidden for smaller groups (NFR-PRV-08).
    min_group_size: int = Field(default=5, ge=1)
    # Leave types (codes) that count as absence; other approved leave is planned time off.
    absence_leave_codes: list[str] = Field(default_factory=lambda: ["SICK"])
    targets: AnalyticsTargets = AnalyticsTargets()
    planning: PlanningConfig = PlanningConfig()
    attrition: AttritionConfig = AttritionConfig()
    skills: SkillsConfig = SkillsConfig()
    scenarios: ScenariosConfig = ScenariosConfig()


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
