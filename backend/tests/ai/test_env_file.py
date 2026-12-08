"""Secrets from backend/.env (NFR-SEC-08). The tests write their own files and never read the developer's."""

import pytest

from app import config
from app.ai.llm.fake import FakeClient
from app.ai.llm.gateway import build_client
from app.config import BACKEND_DIR, load_settings, read_env_file

NAMES = ("GROQ_API_KEY", "HRM_SECRET_KEY", "HRM_ENCRYPTION_KEY", "HRM_ADMIN_PASSWORD")
SECRET = "a-secret-key-that-is-long-enough-123456"


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Use a temporary .env file, without the variables of the developer's own environment."""
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    monkeypatch.setattr(config, "ENV_FILE", path)

    def _write(text, encoding="utf-8"):
        path.write_text(text, encoding=encoding)
        return path
    return _write


@pytest.fixture
def load(tmp_path):
    return lambda: load_settings(tmp_path / "missing.yaml")


def test_nfr_sec_08_secrets_are_read_from_the_env_file(env_file, load):
    env_file(f"GROQ_API_KEY=gsk-file\nHRM_SECRET_KEY={SECRET}\nHRM_ENCRYPTION_KEY=fernet=\n"
             "HRM_ADMIN_PASSWORD='from the file'\n")
    settings = load()
    assert settings.ai.llm.api_key.get_secret_value() == "gsk-file"
    assert settings.security.secret_key == SECRET
    assert settings.security.encryption_key == "fernet="
    assert settings.security.bootstrap_admin_password == "from the file"


def test_nfr_sec_08_real_environment_variables_win(env_file, load, monkeypatch):
    env_file("GROQ_API_KEY=gsk-file\nHRM_ADMIN_PASSWORD=from-the-file\n")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-real")
    settings = load()
    assert settings.ai.llm.api_key.get_secret_value() == "gsk-real"
    assert settings.security.bootstrap_admin_password == "from-the-file"


@pytest.mark.parametrize("line, value", [
    ("KEY=value", "value"),
    ("  KEY = value  ", "value"),
    ("KEY=value # a comment", "value"),
    ("KEY=pass#word", "pass#word"),
    ('KEY="a # b"  # a comment', "a # b"),
    ("KEY=' spaces '", " spaces "),
    ("KEY=a=b==", "a=b=="),
    ("KEY=", ""),
    ("KEY= # a comment", ""),
    ('KEY=""', ""),
])
def test_nfr_sec_08_env_file_syntax(env_file, line, value):
    assert read_env_file(env_file(f"# first a comment\n\n{line}\nLAST=1\n")) == {"KEY": value, "LAST": "1"}


def test_nfr_sec_08_files_from_windows_editors_can_be_read(env_file):
    assert read_env_file(env_file("KEY=value\r\n", encoding="utf-8-sig")) == {"KEY": "value"}
    with pytest.raises(ValueError, match="UTF-8"):
        read_env_file(env_file("KEY=value\n", encoding="utf-16"))


@pytest.mark.parametrize("line", ["gsk-hidden", 'KEY="gsk-hidden', "MY KEY=gsk-hidden"])
def test_nfr_sec_08_a_broken_line_is_reported_without_its_content(env_file, line):
    with pytest.raises(ValueError, match="line 2") as error:
        read_env_file(env_file(f"# comment\n{line}\n"))
    assert "gsk-hidden" not in str(error.value)


def test_nfr_sec_08_a_missing_file_or_empty_values_mean_the_defaults(env_file, load):
    defaults = load()
    assert defaults.ai.llm.api_key is None
    env_file("".join(f"{name}=\n" for name in NAMES))
    assert load() == defaults


def test_nfr_sec_08_the_example_contains_the_groq_key_without_a_value():
    assert read_env_file(BACKEND_DIR / ".env.example") == {"GROQ_API_KEY": ""}


def test_nfr_tst_02_tests_do_not_read_the_env_file_of_the_developer(app):
    assert config.ENV_FILE is None  # switched off in tests/conftest.py before the application is imported
    assert isinstance(app.state.llm.client, FakeClient)


def test_nfr_tst_02_a_key_in_the_env_file_does_not_replace_the_fake_provider(env_file, settings):
    env_file("GROQ_API_KEY=gsk-file\n")
    assert settings.ai.llm.provider == "fake" and isinstance(build_client(settings.ai.llm), FakeClient)
