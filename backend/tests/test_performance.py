"""Performance with 5,000 employees (NFR-PERF-01, NFR-PERF-02, NFR-PERF-04 … NFR-PERF-09).

The company is built once for this module with the seed generator: 5,000 employees
with contracts, salary components, leave, a month of attendance (about 100,000
check-ins), two years of turnover and recruitment history and business figures.
Skip these slower tests with:  uv run pytest -m "not perf"
"""

import time
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database import create_db_engine
from app.main import create_app
from app.platform.security import hash_password
from app.seed import DEMO_ACCOUNTS, DEMO_PASSWORD, _months_back, populate

pytestmark = pytest.mark.perf

EMPLOYEES = 5000


@pytest.fixture(scope="module")
def company(tmp_path_factory):
    settings = Settings()
    settings.security.bcrypt_rounds = 4
    settings.app.uploads_dir = str(tmp_path_factory.mktemp("uploads"))
    settings.ai.llm.provider = "fake"  # never call a real language model (NFR-TST-02)
    settings.ai.workflows.tick_seconds = 0  # no background work; tests call the engine themselves
    engine = create_db_engine("sqlite://", poolclass=StaticPool)
    app = create_app(settings=settings, engine=engine)
    with TestClient(app) as client:
        with app.state.database.session_factory() as db:
            result = populate(db, EMPLOYEES, payroll=False, settings=settings, history_months=1,
                              password_hash=hash_password(DEMO_PASSWORD, rounds=4))
        yield client, settings, result
    engine.dispose()


def login(client, role):
    response = client.post("/api/auth/login", json={"email": DEMO_ACCOUNTS[role][0], "password": DEMO_PASSWORD})
    assert response.status_code == 200


def timed(call):
    start = time.perf_counter()
    response = call()
    return response, time.perf_counter() - start


def test_nfr_perf_01_employee_list_and_search_within_one_second(company):
    client, _settings, result = company
    assert result.employees == EMPLOYEES + result.analytics["signed_hires"]  # + people starting next month
    login(client, "hr")

    departments = client.get("/api/departments").json()
    checks = {
        "first page": {"page": 1, "size": 20},
        "last page": {"page": EMPLOYEES // 20, "size": 20},
        "search by name": {"q": "kaya"},
        "search by employee no": {"q": "E04"},
        "filter by department and status": {"department_id": departments[3]["id"], "status": "active"},
    }
    for name, params in checks.items():
        response, seconds = timed(lambda p=params: client.get("/api/employees", params=p))
        assert response.status_code == 200, name
        assert seconds < 1.0, f"{name} took {seconds:.2f}s"
    assert client.get("/api/employees", params={"size": 1}).json()["total"] == result.employees


def test_nfr_perf_02_payroll_run_within_thirty_seconds(company):
    client, _settings, result = company
    login(client, "payroll")
    year, month = _months_back(date.today(), 1)  # the month with attendance, leave and bonuses
    response, seconds = timed(lambda: client.post("/api/payroll/runs", json={"year": year, "month": month}))
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["employee_count"] >= result.active * 0.95
    assert float(run["total_net"]) > 0
    assert seconds < 30, f"payroll run took {seconds:.1f}s"

    _response, approve_seconds = timed(lambda: client.post(f"/api/payroll/runs/{run['id']}/approve"))
    assert approve_seconds < 30, f"approval took {approve_seconds:.1f}s"


def test_nfr_perf_04_hr_dashboard_within_two_seconds(company):
    client, _settings, result = company
    login(client, "hr")
    departments = client.get("/api/departments").json()
    checks = {
        "whole company": {},
        "one department": {"department_id": departments[3]["id"]},
        "24 months": {"months": 24},
    }
    for name, params in checks.items():
        response, seconds = timed(lambda p=params: client.get("/api/analytics/dashboard", params=p))
        assert response.status_code == 200, name
        assert seconds < 2.0, f"{name} took {seconds:.2f}s"
    login(client, "manager")
    response, seconds = timed(lambda: client.get("/api/analytics/dashboard"))
    assert response.status_code == 200 and response.json()["scope"]["manager_scope"]
    assert seconds < 2.0, f"a manager's organization took {seconds:.2f}s"


def test_nfr_perf_05_workforce_forecast_within_two_seconds(company):
    client, _settings, _result = company
    login(client, "executive")
    departments = client.get("/api/departments").json()
    checks = {
        "whole company, approved plan": {},
        "one department": {"department_id": departments[3]["id"]},
        "24-month horizon": {"horizon": 24},
        "historical trend": {"trend": True},
    }
    for name, params in checks.items():
        response, seconds = timed(lambda p=params: client.get("/api/analytics/forecast", params=p))
        assert response.status_code == 200, name
        assert seconds < 2.0, f"{name} took {seconds:.2f}s"


def test_nfr_perf_06_attrition_model_run_and_risk_pages(company):
    client, _settings, _result = company
    login(client, "hr")
    response, seconds = timed(lambda: client.post("/api/analytics/attrition/models"))
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["rows"] > 40_000 and run["scored"] > 3500  # a year of person-months
    assert seconds < 60, f"the model run took {seconds:.1f}s"
    departments = client.get("/api/departments").json()
    checks = {
        "overview, whole company": ("/api/analytics/attrition", {}),
        "overview, one department": ("/api/analytics/attrition", {"department_id": departments[3]["id"]}),
        "people at high risk": ("/api/analytics/attrition/people", {"level": "high"}),
        "people, last page": ("/api/analytics/attrition/people", {"page": 40, "size": 100}),
    }
    for name, (url, params) in checks.items():
        response, seconds = timed(lambda u=url, p=params: client.get(u, params=p))
        assert response.status_code == 200, name
        assert seconds < 2.0, f"{name} took {seconds:.2f}s"
    login(client, "manager")
    response, seconds = timed(lambda: client.get("/api/analytics/attrition"))
    assert response.status_code == 200 and response.json()["scope"]["manager_scope"]
    assert seconds < 2.0, f"a manager's organization took {seconds:.2f}s"


def test_nfr_perf_07_skills_intelligence_within_two_seconds(company):
    client, _settings, _result = company
    login(client, "hr")
    departments = client.get("/api/departments").json()
    roles = client.get("/api/analytics/skills/roles").json()
    assert roles, "the seeded company has open roles"
    checks = {
        "overview, whole company": ("/api/analytics/skills", {}),
        "overview, one department": ("/api/analytics/skills", {"department_id": departments[3]["id"]}),
        "bench of all roles": ("/api/analytics/skills/roles", {"only": "all"}),
        "matches for a role": (f"/api/analytics/skills/roles/{roles[0]['position_id']}/matches", {}),
    }
    for name, (url, params) in checks.items():
        response, seconds = timed(lambda u=url, p=params: client.get(u, params=p))
        assert response.status_code == 200, name
        assert seconds < 2.0, f"{name} took {seconds:.2f}s"
    login(client, "manager")
    response, seconds = timed(lambda: client.get("/api/analytics/skills"))
    assert response.status_code == 200 and response.json()["scope"]["manager_scope"]
    assert seconds < 2.0, f"a manager's organization took {seconds:.2f}s"


def test_nfr_perf_08_scenario_simulation_and_comparison_within_three_seconds(company):
    client, _settings, _result = company
    login(client, "hr")
    scenarios = client.get("/api/analytics/scenarios").json()
    assert len(scenarios) == 4, "the seeded company has four scenarios"
    for s in scenarios:
        response, seconds = timed(lambda i=s["id"]: client.get(f"/api/analytics/scenarios/{i}/result"))
        assert response.status_code == 200, s["name"]
        assert seconds < 3.0, f"{s['name']} took {seconds:.2f}s"
    response, seconds = timed(lambda: client.get("/api/analytics/scenarios/compare",
                                                 params={"ids": [s["id"] for s in scenarios]}))
    assert response.status_code == 200 and len(response.json()["rows"]) == 5
    assert seconds < 3.0, f"comparing four scenarios took {seconds:.2f}s"


def test_nfr_perf_09_copilot_answers_within_one_second_without_the_model(company):
    """Everything but the language model: retrieval, tools, name search and cards (the rules answer at once)."""
    client, _settings, _result = company
    login(client, "hr")
    for n in range(40):  # about 200 passages, more than a real policy library of this size
        rule = f"Rule {n} about travel, safety and equipment. " * 12
        content = "\n".join(f"## Section {i}\n{rule}" for i in range(5))
        response = client.post("/api/policies", json={"title": f"Performance policy {n}", "content": content})
        assert response.status_code == 201, response.text
    person = client.get("/api/employees", params={"q": "kaya", "status": "active", "size": 1}).json()["items"][0]
    checks = {
        "hr": ["Which rule is about safety equipment?", "What is our headcount?", "What is HR's open workload?",
               f"Terminate {person['employee_no']} on 2030-01-31"],
        "manager": ["Who is on leave in my team today?", "Which leave requests of my team are pending?"],
        "employee": ["How many leave days do I have left?", "Show my payslips", "I want annual leave on 2030-01-15",
                     "Which trainings do you recommend for me?", "Show open internal jobs"],
    }
    for role, questions in checks.items():
        login(client, role)
        for question in questions:
            response, seconds = timed(lambda q=question: client.post("/api/copilot/ask", json={"message": q}))
            assert response.status_code == 200, question
            assert response.json()["answer"]["answer"]["kind"] in ("policy", "data", "action"), question
            assert seconds < 1.0, f"{question} took {seconds:.2f}s"
