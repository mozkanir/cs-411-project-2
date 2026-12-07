"""Employee retention & attrition prediction (FR-ANL-15…20) and its privacy, reliability and configuration
rules (NFR-PRV-08, NFR-PRV-09, NFR-REL-04, NFR-MOD-05).

The fixture company (``org``) gets a 30-person support team that reports to Lena. Over the last year ten
agents resigned, each after months of 3 hours of overtime a day; two were dismissed; two agents who stay
work the same overtime. The model must learn that overtime raises the risk and rank those two first.
"""

from datetime import date, timedelta

import pytest

from app.analytics.attrition import features as ft
from app.analytics.dashboard import kpis
from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification
from tests.analytics.conftest import Person
from tests.analytics.test_dashboard import terminate

LEAVERS, DISMISSED, BUSY = range(0, 10), range(10, 12), (12, 13)


@pytest.fixture
def support(client, org, as_person, attend, settings):
    settings.analytics.attrition.min_exits = 5
    as_person(org.hr)
    dep = client.post("/api/departments", json={"name": "Support", "code": "SUP"}).json()["id"]
    position = client.post("/api/positions", json={"title": "Support Agent", "department_id": dep,
                                                   "planned_headcount": 40}).json()["id"]
    agents = []
    for i in range(30):
        created = client.post("/api/employees", json={
            "first_name": f"Agent{i:02d}", "last_name": "Test", "email": f"agent{i}@company.com",
            "position_id": position, "manager_id": org.lead.employee_id, "hire_date": str(org.hired)}).json()
        agents.append(Person(f"agent{i}@company.com", created["employee"]["id"], created["temporary_password"]))
    months = kpis.last_months(date.today(), 12)
    exit_month = {i: months[2 + i] for i in LEAVERS} | {10: months[5], 11: months[8]}
    for m in months:
        employed = [a for i, a in enumerate(agents) if i not in exit_month or exit_month[i] >= m]
        busy = [a for i, a in enumerate(agents) if i in LEAVERS or i in BUSY]
        hours = {(a.employee_id, d): 11 for a in busy for d in _days(m)}
        attend(employed + org.everyone, m, hours=hours)
    for i, month in exit_month.items():
        terminate(client, agents[i], kpis.bounds(month)[0] + timedelta(days=14),
                  "Resignation" if i in LEAVERS else "Dismissal")
    return dep, agents


def _days(month):
    first, last = kpis.bounds(month)
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def train(client):
    response = client.post("/api/analytics/attrition/models")
    assert response.status_code == 201, response.text
    return response.json()


# ---------- FR-ANL-15: the pipeline learns from person-months ----------

def test_fr_anl_15_model_learns_voluntary_exits_from_person_months_without_protected_attributes(
        client, org, support, as_person, db):
    as_person(org.hr)
    run = train(client)
    assert run["status"] == "active" and run["as_of"] == str(date.today())
    assert run["exits"] == 10  # the two dismissals are not voluntary exits
    assert run["rows"] > 12 * 30 and run["people"] == 40
    assert run["scored"] == 28  # 40 employees − 12 who left (the HR, executive and payroll users have no record)
    keys = [f["key"] for f in run["features"]]
    assert sorted(keys) == sorted(ft.KEYS) and not {"age", "birth_date", "department_id"} & set(keys)
    overtime = next(f for f in run["features"] if f["key"] == "overtime_hours")
    assert overtime["direction"] == "raises" and overtime["odds_ratio"] > 1.2  # per 10 h a month
    assert run["features"][0]["key"] == "overtime_hours"  # sorted by strength
    assert db.query(AuditLog).filter_by(action="attrition_model.trained").count() == 1
    as_person(org.devs[0])
    assert client.post("/api/analytics/attrition/models").status_code == 403
    as_person(org.executive)
    assert client.post("/api/analytics/attrition/models").status_code == 403  # executives read, HR trains
    assert client.get("/api/analytics/attrition/models").json()[0]["id"] == run["id"]


# ---------- FR-ANL-16: how good the model is ----------

def test_fr_anl_16_model_is_measured_by_cross_validation_against_a_baseline_and_a_backtest(client, org, support,
                                                                                            as_person):
    as_person(org.hr)
    run = train(client)
    assert run["auc"] > 0.8 and run["baseline_auc"] is not None and run["auc"] > run["baseline_auc"]
    assert [b["label"] for b in run["calibration"]] == ["Lowest 20 %", "20–40 %", "40–60 %", "60–80 %", "Highest 20 %"]
    assert sum(b["actual"] for b in run["calibration"]) == 10
    assert run["calibration"][-1]["actual"] >= 8  # the leavers sit in the riskiest fifth
    h = run["holdout"]
    assert h["period"] == f"{kpis.label(kpis.last_months(date.today(), 3)[0])} – {kpis.label(kpis.last_months(date.today(), 1)[0])}"
    assert h["exits"] == 3 and h["captured"] == 3 and h["auc"] > 0.8


def test_nfr_rel_04_failed_training_keeps_the_active_model(client, org, support, as_person, settings, db):
    as_person(org.hr)
    first = train(client)
    settings.analytics.attrition.min_exits = 50
    response = client.post("/api/analytics/attrition/models")
    assert response.status_code == 422 and "voluntary exits" in response.json()["detail"]
    runs = client.get("/api/analytics/attrition/models").json()
    assert [(r["id"], r["status"]) for r in runs] == [(first["id"], "active")]


# ---------- FR-ANL-17: the overview ----------

def test_fr_anl_17_overview_shows_expected_exits_departments_and_drivers(client, org, support, as_person):
    dep, _agents = support
    as_person(org.hr)
    assert client.get("/api/analytics/attrition").json()["model"] is None  # before the first run
    train(client)
    d = client.get("/api/analytics/attrition").json()
    assert (d["scope"]["label"], d["scope"]["employees"], d["scope"]["can_see_people"]) == ("Whole company", 28, True)
    assert [k["key"] for k in d["kpis"]] == ["expected_exits", "predicted_rate", "high_risk", "regretted", "actions",
                                             "auc"]
    expected = next(k for k in d["kpis"] if k["key"] == "expected_exits")
    assert expected["previous"] == 10 and expected["compared_to"] == "last 12 months"
    rows = {r["name"]: r for r in d["departments"]}
    # Twelve colleagues left Support within the year: that, not overtime, is the main reason for most agents.
    assert rows["Support"]["people"] == 18 and rows["Support"]["main_factor"] == "Colleagues who left the department"
    assert rows["Support"]["past_rate"] > 30 and not rows["Support"]["suppressed"]
    assert rows["Sales"]["suppressed"] and rows["Sales"]["expected_exits"] is None  # 3 people (NFR-PRV-08)
    overtime = next(x for x in d["drivers"] if x["key"] == "overtime_hours")
    assert overtime["people"] >= 2
    assert sum(b["count"] for b in d["distribution"]) == 28

    drilled = client.get("/api/analytics/attrition", params={"department_id": dep}).json()
    assert drilled["scope"]["label"] == "Support" and drilled["scope"]["employees"] == 18
    as_person(org.executive)
    exec_view = client.get("/api/analytics/attrition").json()
    assert exec_view["scope"]["can_see_people"] is False and exec_view["kpis"]
    csv = client.get("/api/analytics/attrition.csv")
    assert csv.status_code == 200 and "Support" in csv.text and "Agent" not in csv.text  # no names


def test_fr_anl_17_managers_see_their_organization(client, org, support, as_person):
    as_person(org.hr)
    train(client)
    as_person(org.lead)
    d = client.get("/api/analytics/attrition").json()
    assert (d["scope"]["label"], d["scope"]["manager_scope"], d["scope"]["employees"]) == ("Your organization", True, 24)
    assert d["since"] is None and d["scope"]["can_train"] is False
    as_person(org.devs[0])
    assert client.get("/api/analytics/attrition").status_code == 403


# ---------- FR-ANL-18: individual risks and their reasons ----------

def test_fr_anl_18_hr_sees_ranked_risks_with_reasons_and_suggested_actions(client, org, support, as_person, db):
    _dep, agents = support
    as_person(org.hr)
    train(client)
    page = client.get("/api/analytics/attrition/people", params={"size": 5}).json()
    assert page["total"] == 28
    top = {p["employee_id"] for p in page["items"][:2]}
    assert top == {agents[i].employee_id for i in BUSY}  # the two who work like the leavers did
    first = page["items"][0]
    assert first["level"] in ("medium", "high") and first["factors"][0]["key"] == "overtime_hours"
    assert first["factors"][0]["text"].startswith("60 h overtime a month")  # 66 h, counted up to the cap of 60
    probabilities = [p["probability"] for p in page["items"]]
    assert probabilities == sorted(probabilities, reverse=True)
    assert client.get("/api/analytics/attrition/people", params={"level": "low"}).json()["total"] < 28
    assert client.get("/api/analytics/attrition/people", params={"q": "agent12"}).json()["total"] == 1

    detail = client.get(f"/api/analytics/attrition/people/{first['employee_id']}").json()
    assert len(detail["all_factors"]) == len(ft.FEATURES) and detail["history"][0]["probability"] == first["probability"]
    assert detail["suggestions"][0]["action_type"] == "workload"
    assert db.query(AuditLog).filter_by(action="attrition.risks_viewed").count() == 3
    assert db.query(AuditLog).filter_by(action="attrition.risk_viewed", entity_id=first["employee_id"]).count() == 1


def test_nfr_prv_09_individual_risks_only_for_hr_and_the_direct_manager(client, org, support, as_person):
    _dep, agents = support
    as_person(org.hr)
    train(client)
    as_person(org.lead)  # Lena: her 6 developers and 18 agents, never herself
    page = client.get("/api/analytics/attrition/people", params={"size": 100}).json()
    assert page["total"] == 24 and org.lead.employee_id not in {p["employee_id"] for p in page["items"]}
    detail = client.get(f"/api/analytics/attrition/people/{agents[12].employee_id}").json()
    pay = next(f for f in detail["all_factors"] if f["key"] == "pay_vs_peers")
    assert "%" not in pay["text"]  # managers do not see pay values (NFR-PRV-04)
    assert client.get(f"/api/analytics/attrition/people/{agents[12].employee_id}").status_code == 200
    assert client.get(f"/api/analytics/attrition/people/{org.sales[0].employee_id}").status_code == 403
    as_person(org.executive)  # aggregates only
    assert client.get("/api/analytics/attrition/people").status_code == 403
    assert client.get(f"/api/analytics/attrition/people/{agents[12].employee_id}").status_code == 403
    as_person(org.devs[0])  # employees never see risks, not even their own
    assert client.get(f"/api/analytics/attrition/people/{org.devs[0].employee_id}").status_code == 403
    assert client.get("/api/analytics/attrition/people").status_code == 403


# ---------- FR-ANL-19: retention actions ----------

def test_fr_anl_19_retention_actions_are_planned_notified_and_completed(client, org, support, as_person, db):
    _dep, agents = support
    as_person(org.hr)
    train(client)
    url = "/api/analytics/attrition/actions"
    due = str(date.today() + timedelta(days=7))
    created = client.post(url, json={"employee_id": agents[12].employee_id, "action_type": "workload",
                                     "due_date": due, "note": "Move two queues to the new hire"})
    assert created.status_code == 201, created.text
    action = created.json()
    assert (action["action_label"], action["status"], action["created_by_name"]) == (
        "Reduce workload and overtime", "planned", "Hr")
    assert action["risk"] is not None
    lena_user = db.query(Notification).filter(Notification.title == "Retention action planned").all()
    assert len(lena_user) == 1 and "Agent12 Test" in lena_user[0].body  # the manager, never the employee
    assert client.post(url, json={"employee_id": agents[13].employee_id, "action_type": "career",
                                  "due_date": str(date.today() - timedelta(days=1))}).status_code == 422

    as_person(org.lead)  # the direct manager plans one too: HR is told
    mine = client.post(url, json={"employee_id": agents[13].employee_id, "action_type": "stay_interview",
                                  "due_date": due})
    assert mine.status_code == 201
    assert db.query(Notification).filter(Notification.title == "Retention action planned").count() == 2
    assert {a["employee_id"] for a in client.get(url).json()} == {agents[12].employee_id, agents[13].employee_id}
    done = client.patch(f"{url}/{action['id']}", json={"status": "done", "outcome": "Overtime halved"})
    assert done.status_code == 200 and (done.json()["status"], done.json()["outcome"]) == ("done", "Overtime halved")
    assert client.patch(f"{url}/{action['id']}", json={"status": "cancelled"}).status_code == 409

    as_person(org.devs[0])  # a colleague
    assert client.post(url, json={"employee_id": agents[12].employee_id, "action_type": "workload",
                                  "due_date": due}).status_code == 403
    assert client.get(url).status_code == 403
    as_person(org.hr)
    d = client.get("/api/analytics/attrition").json()
    assert (d["actions"]["planned"], d["actions"]["done"]) == (1, 1)
    person = client.get(f"/api/analytics/attrition/people/{agents[13].employee_id}").json()
    assert person["open_action"]["action_label"] == "Stay interview"


# ---------- FR-ANL-20: retraining, change and notifications ----------

def test_fr_anl_20_retraining_compares_risks_and_tells_managers(client, org, support, as_person, db):
    _dep, agents = support
    as_person(org.hr)
    train(client)
    lena = db.query(Notification).filter(Notification.title == "Attrition risk in your team").all()
    assert len(lena) == 1 and "team" in lena[0].body  # Lena's busy agents became high risk
    agents_notified = db.query(Notification).filter(Notification.title.like("%ttrition%")).all()
    assert all("Agent" not in (n.body or "") for n in agents_notified)  # nobody is told their own risk
    second = train(client)
    runs = client.get("/api/analytics/attrition/models").json()
    assert [r["status"] for r in runs] == ["active", "archived"] and runs[0]["id"] == second["id"]
    page = client.get("/api/analytics/attrition/people").json()
    assert all(p["previous_probability"] is not None for p in page["items"])
    # Same people, same risks: nobody newly at high risk, so no new manager notification.
    assert db.query(Notification).filter(Notification.title == "Attrition risk in your team").count() == 1
    train(client)  # a third run: the oldest keeps its figures but loses its personal scores (NFR-PRV-09)
    runs = client.get("/api/analytics/attrition/models").json()
    assert [r["has_scores"] for r in runs] == [True, True, False] and runs[2]["auc"] is not None


def test_nfr_mod_05_risk_bands_and_horizon_are_configurable(client, org, support, as_person, settings):
    as_person(org.hr)
    train(client)
    before = client.get("/api/analytics/attrition/people", params={"size": 100}).json()["items"]
    settings.analytics.attrition.high_risk = 0.05
    settings.analytics.attrition.medium_risk = 0.02
    settings.analytics.attrition.horizon_months = 6
    train(client)
    after = {p["employee_id"]: p for p in client.get("/api/analytics/attrition/people",
                                                     params={"size": 100}).json()["items"]}
    assert sum(p["level"] == "high" for p in after.values()) > sum(p["level"] == "high" for p in before)
    assert all(after[p["employee_id"]]["probability"] < p["probability"] for p in before if p["probability"] > 1)
