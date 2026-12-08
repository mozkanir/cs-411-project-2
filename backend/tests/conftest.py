"""Shared test fixtures.

Every test gets a fresh application backed by an in-memory SQLite database, so
tests are fast and independent of each other (Testability).
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app import config

config.ENV_FILE = None  # never read the developer's .env; before app.main, which loads the settings on import

from app.config import Settings
from app.database import create_db_engine
from app.main import create_app
from app.platform.security import hash_password
from app.platform.users.models import User

ADMIN_EMAIL = "admin@hrm.local"
ADMIN_PASSWORD = "admin12345"
DEFAULT_PASSWORD = "password123"


@pytest.fixture
def settings(tmp_path) -> Settings:
    settings = Settings()
    settings.security.bcrypt_rounds = 4  # fast hashing in tests
    settings.app.uploads_dir = str(tmp_path / "uploads")  # never write into the project folder
    settings.ai.llm.provider = "fake"  # never call a real language model (NFR-TST-02)
    settings.ai.workflows.tick_seconds = 0  # no background work; tests call the engine themselves
    return settings


@pytest.fixture
def engine():
    # StaticPool keeps a single connection, so the in-memory database is shared
    # by all sessions of one test.
    engine = create_db_engine("sqlite://", poolclass=StaticPool)
    yield engine
    engine.dispose()


@pytest.fixture
def app(settings, engine):
    return create_app(settings=settings, engine=engine)


@pytest.fixture
def client(app):
    with TestClient(app) as client:  # runs startup: creates tables, registers events, bootstrap admin
        yield client


@pytest.fixture
def db(app, client):
    session = app.state.database.session_factory()
    yield session
    session.close()


@pytest.fixture
def make_user(db):
    """Create a user directly in the database: make_user("ayse@x.com", "employee", "manager")."""

    def _make(email: str, *roles: str, password: str = DEFAULT_PASSWORD, active: bool = True) -> User:
        user = User(email=email, full_name=email.split("@")[0].title(),
                    password_hash=hash_password(password, rounds=4), is_active=active)
        user.set_roles(list(roles) or ["employee"])
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def login(client):
    """Sign the test client in as the given user."""

    def _login(email: str, password: str = DEFAULT_PASSWORD):
        response = client.post("/api/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        return response

    return _login


@pytest.fixture
def as_admin(login):
    login(ADMIN_EMAIL, ADMIN_PASSWORD)
