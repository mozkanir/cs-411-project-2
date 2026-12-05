import pytest
from pydantic import ValidationError

from app.config import load_settings


def test_nfr_mod_01_defaults_are_used_when_config_file_is_missing(tmp_path):
    settings = load_settings(tmp_path / "missing.yaml")

    assert settings.working_time.standard_hours_per_day == 8
    assert {(t.code, t.annual_days) for t in settings.leave_types} == {
        ("ANNUAL", 14),
        ("SICK", 10),
        ("UNPAID", 0),
    }
    assert settings.payroll.income_tax_rate == 0.15
    assert settings.payroll.social_security_rate == 0.14


def test_nfr_mod_01_business_rules_can_be_changed_in_config(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        "working_time:\n  standard_hours_per_day: 7.5\n"
        "payroll:\n  income_tax_rate: 0.20\n",
        encoding="utf-8",
    )

    settings = load_settings(config)

    assert settings.working_time.standard_hours_per_day == 7.5
    assert settings.payroll.income_tax_rate == 0.20
    # Keys that are not given keep their defaults.
    assert settings.payroll.social_security_rate == 0.14


def test_nfr_mod_01_invalid_config_is_rejected_at_startup(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("payroll:\n  income_tax_rate: 1.5\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_settings(config)


def test_project_config_file_is_valid():
    load_settings()
