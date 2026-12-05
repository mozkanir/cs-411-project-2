from sqlalchemy import create_engine

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_nfr_rel_02_health_reports_ok_when_database_is_reachable(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_nfr_rel_02_health_reports_degraded_when_database_is_unreachable(engine):
    app = create_app(settings=Settings(), engine=engine)
    with TestClient(app) as client:
        # Point the application at a database that cannot be opened.
        broken = create_engine("sqlite:///Z:/does/not/exist/hrm.db")
        app.state.database.session_factory.configure(bind=broken)

        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unavailable"}
