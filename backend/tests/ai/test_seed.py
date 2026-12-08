"""The demo data of Module 4 (app/seed_ai.py): every demo account finds something to see and to decide.

The company is created once for this file. A provider is configured while it is created, and any call to it fails the
tests: the seed script must work without a language model (NFR-TST-02).
"""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.pool import StaticPool

from app.ai.engagement.models import SurveyAnswer, SurveyParticipation
from app.ai.llm.http_client import ChatCompletionsClient
from app.config import Settings
from app.database import create_db_engine
from app.main import create_app
from app.platform.audit.models import AuditLog
from app.platform.security import hash_password
from app.seed import DEMO_PASSWORD, populate
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    settings = Settings()
    settings.security.bcrypt_rounds = 4
    settings.app.uploads_dir = str(tmp_path_factory.mktemp("uploads"))
    settings.ai.llm.provider = "fake"
    settings.ai.workflows.tick_seconds = 0
    with_provider = settings.model_copy(deep=True)
    with_provider.ai.llm.provider = "local"

    def forbidden(*_args, **_kwargs):
        raise AssertionError("The seed script called a language model")

    engine = create_db_engine("sqlite://", poolclass=StaticPool)
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as client, pytest.MonkeyPatch.context() as patch:
        patch.setattr(ChatCompletionsClient, "chat", forbidden)
        with app.state.database.session_factory() as db:
            result = populate(db, 300, attendance=False, payroll=False, settings=with_provider, history_months=1,
                              password_hash=hash_password(DEMO_PASSWORD, rounds=4))
            yield client, db, result.ai
    engine.dispose()


@pytest.fixture
def get(seeded):
    """get("hr", "/api/surveys"): the answer of the API for a demo account."""
    client = seeded[0]

    def _get(role, path, **params):
        email, password = (ADMIN_EMAIL, ADMIN_PASSWORD) if role == "admin" else (f"{role}@hrm.demo", DEMO_PASSWORD)
        assert client.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200
        response = client.get(path, params=params)
        assert response.status_code == 200, response.text
        return response.json()
    return _get


def test_nfr_tst_02_seeding_is_complete_and_calls_no_language_model(seeded):
    _client, db, result = seeded
    assert result["policies"] == 6 and result["workflows"] == 8 and result["recommendations"] == 9
    assert result["surveys"] == 4 and result["campaigns"] == 3 and result["awards"] == 3
    calls = db.scalars(select(AuditLog.details).where(AuditLog.action == "llm.call")).all()
    assert calls and all("provider=fake" in c and "outcome=offline" in c for c in calls)


@pytest.mark.parametrize("question, title, figure", [
    ("How many days per week can I work from home?", "Remote work policy", "3 days"),
    ("Can I carry over unused leave?", "Annual leave policy", "5 unused days"),
    ("What is the daily meal limit on a business trip?", "Travel and expense policy", "900 TRY"),
    ("When do I need a medical report?", "Sick leave policy", "second day"),
    ("May I accept a gift from a supplier?", "Code of conduct", "500 TRY"),
    ("How much is the learning budget?", "Benefits guide", "15,000 TRY"),
])
def test_fr_ai_01_the_demo_policies_answer_typical_questions(seeded, get, question, title, figure):
    get("employee", "/api/copilot/status")
    answer = seeded[0].post("/api/copilot/ask", json={"message": question}).json()["answer"]
    assert answer["answer"]["kind"] == "policy" and figure in answer["text"]
    assert title in [s["title"] for s in answer["answer"]["sources"]]


def test_fr_ai_10_every_approver_has_a_request_to_decide(get):
    waiting = {role: {i["workflow_name"] for i in get(role, "/api/workflows/inbox")} for role in ("manager", "admin", "hr")}
    assert waiting["manager"] == waiting["admin"] == {"Equipment & system access"}
    assert waiting["hr"] == {"Equipment & system access", "Internal transfer", "Sick leave from a medical report"}
    assert any(i["escalated"] for i in get("hr", "/api/workflows/inbox"))


def test_fr_ai_12_the_history_of_the_demo_requests_is_in_order(get):
    now = datetime.now(timezone.utc)
    items = get("hr", "/api/workflows/instances", scope="all")["items"]
    assert {i["status"] for i in items} == {"completed", "rejected", "running"}
    for item in items:
        history = get("hr", f"/api/workflows/instances/{item['id']}")["history"]
        times = [datetime.fromisoformat(t) for step in history for t in (step["created_at"], step["finished_at"]) if t]
        assert times == sorted(times) and times[-1] <= now
    for role in ("manager", "admin", "hr"):  # nothing escalates as soon as the demo starts
        assert all(datetime.fromisoformat(i["due_at"]) > now for i in get(role, "/api/workflows/inbox") if i["due_at"])


def test_fr_ai_18_recommendations_are_in_every_state(get):
    total = get("hr", "/api/recommendations/oversight")["total"]
    assert min(total[status] for status in ("pending", "accepted", "overridden", "rejected")) >= 1
    for role in ("hr", "manager", "recruiter"):
        assert "pending" in {i["status"] for i in get(role, "/api/recommendations")["items"]}


def test_nfr_prv_14_the_demo_surveys_show_hidden_departments_and_keep_answers_anonymous(seeded, get):
    latest = get("hr", "/api/engagement")["latest"]
    hidden = {d["name"] for d in latest["departments"] if d["suppressed"]}
    assert {"Finance", "Marketing"} <= hidden and any(not d["suppressed"] for d in latest["departments"])
    assert not {"user_id", "employee_id"} & set(SurveyAnswer.__table__.columns.keys())
    surveys = {s["status"]: s["id"] for s in get("hr", "/api/surveys")}
    assert set(surveys) == {"draft", "open", "closed"}
    took_part = set(seeded[1].scalars(select(SurveyParticipation.survey_id)))
    assert took_part == {surveys["open"]}  # who took part is forgotten when a survey has ended
    assert [s["answered"] for s in get("employee", "/api/surveys/mine")] == [False]


def test_fr_ai_22_recognition_programs_are_in_every_phase(get):
    assert {c["status"] for c in get("hr", "/api/recognition/campaigns")} == {"open", "selection", "announced"}
    wall = get("employee", "/api/recognition/wall")
    assert len(wall) == 3 and all(datetime.fromisoformat(a["announced_at"]).date() < date.today() for a in wall)


def test_fr_ai_13_hr_can_finish_the_demo_report_and_the_transfer(seeded, get):
    """Last in this file, because it changes the shared company."""
    client = seeded[0]
    for item in get("hr", "/api/workflows/inbox"):
        if item["workflow_name"] == "Equipment & system access":
            continue
        response = client.post(f"/api/workflows/steps/{item['step_id']}/approve", json={})
        assert response.status_code == 200 and response.json()["error"] is None, response.text
        assert response.json()["status"] == ("running" if item["workflow_name"] == "Internal transfer" else "completed")
