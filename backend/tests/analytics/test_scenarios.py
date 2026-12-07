"""Scenario analysis & decision support (FR-ANL-27…32) and its privacy and configuration rules (NFR-PRV-11,
NFR-MOD-07).

The fixture company (``org``) was founded two years ago and nobody has left. With a flat approved plan (no growth,
no raise) the baseline keeps everyone and hires nobody; with a 50,000 salary for everyone, every cost below can be
checked by hand.
"""

import json
from datetime import date

import pytest

from app.analytics.planning import forecast as fc
from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification
from tests.analytics.conftest import last_month
from tests.analytics.test_attrition import support, train  # noqa: F401  (support is a fixture)
from tests.analytics.test_dashboard import contracts_and_payroll

URL = "/api/analytics/scenarios"
MONTHS = [f"{y}-{m:02d}" for y, m in fc.next_months(date.today(), 24)]


@pytest.fixture
def paid(client, org, as_person):
    contracts_and_payroll(client, org, as_person, last_month())
    as_person(org.executive)
    plan = client.post("/api/analytics/workforce-plans", json={"name": "Flat", "revenue_growth_pct": 0,
                                                               "productivity_change_pct": 0}).json()
    assert client.post(f"/api/analytics/workforce-plans/{plan['id']}/approve").status_code == 200
    as_person(org.hr)
    return org


@pytest.fixture
def scenario(client):
    def _create(name="Backend growth", changes=(), **fields):
        response = client.post(URL, json={"name": name, "changes": list(changes), **fields})
        assert response.status_code == 201, response.text
        return response.json()
    return _create


def result(client, scenario_id):
    response = client.get(f"{URL}/{scenario_id}/result")
    assert response.status_code == 200, response.text
    return response.json()


def hire(org, people=2, month=1, **extra):
    return {"kind": "hire", "department_id": org.backend, "people": people, "start_month": MONTHS[month], **extra}


# ---------- FR-ANL-27 and FR-ANL-32: scenarios, submission and the executive's decision ----------

def test_fr_anl_27_scenarios_are_validated_and_only_drafts_change(client, paid, scenario):
    org = paid
    s = scenario(changes=[hire(org, note="Platform team")], description="More capacity for the release")
    assert (s["status"], s["created_by_name"], s["can_edit"]) == ("draft", "Hr", True)
    assert s["changes"][0]["label"] == f"Hire 2 people in Backend from {_text(MONTHS[1])}"
    assert client.post(URL, json={"name": "backend GROWTH"}).status_code == 409  # unique names
    bad = [
        ({"kind": "reduce", "department_id": org.backend, "start_month": MONTHS[1]}, 422),          # no people
        ({"kind": "transfer", "department_id": org.backend, "target_department_id": org.backend,
          "start_month": MONTHS[1]}, 422),                                                           # same department
        ({"kind": "hire", "department_id": 999, "people": 1, "start_month": MONTHS[1]}, 404),
        ({"kind": "raise", "start_month": "2027-13"}, 422),                                          # not a month
        ({"kind": "training", "start_month": MONTHS[1]}, 422),                                       # no competency
        ({"kind": "hire", "position_id": org.sales_position, "department_id": org.backend, "people": 1,
          "start_month": MONTHS[1]}, 422),                                                           # role elsewhere
    ]
    for change, status in bad:
        assert client.post(URL, json={"name": "X", "changes": [change]}).status_code == status, change
    changed = client.put(f"{URL}/{s['id']}", json={"name": "Backend growth", "changes": [hire(org, 3)]})
    assert changed.status_code == 200 and changed.json()["changes"][0]["people"] == 3
    role = client.post(URL, json={"name": "Role", "changes": [{"kind": "hire", "position_id": org.dev_position,
                                                               "people": 1, "start_month": MONTHS[1]}]}).json()
    assert role["changes"][0]["department_id"] == org.backend  # the role's department


def test_fr_anl_32_executives_decide_on_submitted_scenarios(client, paid, scenario, as_person, db):
    org = paid
    s = scenario(changes=[hire(org)])
    empty = scenario("Nothing")
    assert client.post(f"{URL}/{empty['id']}/submit").status_code == 422  # nothing to decide on
    submitted = client.post(f"{URL}/{s['id']}/submit").json()
    assert (submitted["status"], submitted["submitted_by_name"]) == ("submitted", "Hr")
    assert client.put(f"{URL}/{s['id']}", json={"name": "Backend growth"}).status_code == 409  # locked
    assert client.delete(f"{URL}/{s['id']}").status_code == 409
    assert client.post(f"{URL}/{s['id']}/decide", json={"accept": True}).status_code == 403  # HR prepares only
    assert db.query(Notification).filter_by(title="Scenario waiting for your decision").count() == 1

    as_person(org.executive)
    assert client.get(f"{URL}/{s['id']}").json()["can_decide"] is True
    assert client.post(f"{URL}/{s['id']}/decide", json={"accept": False}).status_code == 422  # a reason is needed
    decided = client.post(f"{URL}/{s['id']}/decide", json={"accept": False, "note": "Hire in Sales first"}).json()
    assert (decided["status"], decided["decided_by_name"], decided["decision_note"]) == \
        ("rejected", "Ceo", "Hire in Sales first")
    assert client.post(f"{URL}/{s['id']}/decide", json={"accept": True}).status_code == 409
    assert db.query(Notification).filter_by(title="Scenario rejected").count() == 1  # HR, the author
    copy = client.post(f"{URL}/{s['id']}/copy").json()
    assert (copy["name"], copy["status"], len(copy["changes"])) == ("Backend growth (copy)", "draft", 1)
    assert client.delete(f"{URL}/{s['id']}").status_code == 204  # a rejected scenario may go
    actions = {a.action for a in db.query(AuditLog).filter(AuditLog.action.like("scenario.%"))}
    assert {"scenario.created", "scenario.submitted", "scenario.rejected", "scenario.deleted"} <= actions


def test_fr_anl_32_an_accepted_scenario_becomes_a_draft_workforce_plan(client, paid, scenario, as_person, db):
    org = paid
    s = scenario(changes=[hire(org, 2)], salary_increase_pct=8)
    assert client.post(f"{URL}/{s['id']}/plan").status_code == 409  # not accepted yet
    client.post(f"{URL}/{s['id']}/submit")
    as_person(org.executive)
    client.post(f"{URL}/{s['id']}/decide", json={"accept": True, "note": "Go"})
    assert db.query(Notification).filter_by(title="Scenario accepted").count() == 1
    as_person(org.hr)
    done = client.post(f"{URL}/{s['id']}/plan").json()
    assert done["result_plan_name"] == "Backend growth (plan)"
    plan = client.get(f"/api/analytics/workforce-plans/{done['result_plan_id']}").json()
    assert (plan["status"], plan["salary_increase_pct"]) == ("draft", 8)
    assert {t["department_id"]: t["headcount"] for t in plan["targets"]} == {org.backend: 8}  # 6 + 2
    assert client.post(f"{URL}/{s['id']}/plan").status_code == 409  # once


# ---------- FR-ANL-28 and FR-ANL-29: simulation and business impact ----------

def test_fr_anl_28_baseline_is_the_forecast_and_hires_change_headcount_and_cost(client, paid, scenario):
    org = paid
    s = scenario(changes=[hire(org, 2, month=1)])
    data = result(client, s["id"])
    forecast = client.get("/api/analytics/forecast").json()
    plan = [m["plan"] for m in forecast["months"] if m["forecast"]]
    assert [m["baseline_headcount"] for m in data["months"]] == plan  # the same model as the forecast
    assert data["basis"]["plan_name"] == "Flat" and data["basis"]["employees"] == 10
    assert [m["headcount"] for m in data["months"]][:3] == [10, 12, 12]
    impact = data["impact"]
    assert impact["labor_cost"] == pytest.approx(2 * 50_000 * 11)       # two more salaries from month 2
    assert impact["one_off"] == pytest.approx(2 * 3 * 50_000)           # hiring: 3 months of pay each
    assert impact["net"] == pytest.approx(-1_400_000) and impact["verdict"] == "worse"
    assert impact["headcount_end"] == 2
    kpis = {k["key"]: k for k in data["kpis"]}
    assert (kpis["headcount"]["value"], kpis["headcount"]["previous"], kpis["headcount"]["compared_to"]) == \
        (12, 10, "the plan")
    backend = next(r for r in data["departments"] if r["department_id"] == org.backend)
    assert (backend["baseline_end"], backend["end"], backend["changes"]) == (6, 8, [s["changes"][0]["label"]])


def test_fr_anl_28_simulate_without_saving_and_with_every_kind_of_change(client, paid, db):
    org = paid
    from app.talent.competencies.models import Competency
    competency = Competency(name="Python", category="Technical")
    db.add(competency)
    db.commit()
    body = {"name": "Everything", "revenue_growth_pct": 10, "changes": [
        hire(org, 1, 2, amount=60_000),
        {"kind": "reduce", "department_id": org.sales_department, "people": 1, "mode": "layoff", "start_month": MONTHS[1]},
        {"kind": "freeze", "start_month": MONTHS[1], "end_month": MONTHS[3]},
        {"kind": "transfer", "department_id": org.sales_department, "target_department_id": org.backend, "people": 1,
         "start_month": MONTHS[4]},
        {"kind": "raise", "department_id": org.engineering, "percent": 10, "start_month": MONTHS[2]},
        {"kind": "pay_equity", "percent": 5, "start_month": MONTHS[1]},
        {"kind": "bonus", "department_id": org.backend, "amount": 1000, "start_month": MONTHS[1]},
        {"kind": "retention", "department_id": org.backend, "percent": -20, "amount": 5000, "start_month": MONTHS[0]},
        {"kind": "training", "competency_id": competency.id, "level": 3, "start_month": MONTHS[2]},
    ]}
    response = client.post(f"{URL}/simulate", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["basis"]["scenario_id"] is None and data["basis"]["revenue_growth_pct"] == 10
    assert len(data["changes"]) == 10  # nine changes and the objectives
    costs = {c["key"]: c for c in data["costs"]}
    assert costs["severance"]["scenario"] == pytest.approx(3 * 50_000)
    assert costs["bonus"]["scenario"] == pytest.approx(6 * 1000, rel=0.2)  # Backend's people in the month
    assert costs["programme"]["scenario"] == pytest.approx(12 * 5000)
    assert client.get(URL).json() == []  # nothing was saved


def test_fr_anl_29_each_change_alone_interaction_and_sensitivity(client, paid, scenario):
    org = paid
    s = scenario(changes=[hire(org, 1, 1), {"kind": "raise", "department_id": org.backend, "percent": 10,
                                            "start_month": MONTHS[6]}])
    data = result(client, s["id"])
    alone = {c["kind"]: c for c in data["changes"]}
    assert alone["hire"]["net"] == pytest.approx(-(50_000 * 11 + 3 * 50_000))
    assert alone["raise"]["labor_cost"] == pytest.approx(6 * 5_000 * 6)  # 10 % for six developers, six months
    assert data["interaction"] == pytest.approx(-5_000 * 6, abs=1)       # the new developer gets the raise too
    keys = {x["key"] for x in data["sensitivity"]}
    assert {"attrition", "growth", "hiring_cost", "unfilled"} <= keys
    cost = next(x for x in data["sensitivity"] if x["key"] == "hiring_cost")
    assert cost["net_low"] == pytest.approx(data["impact"]["net"] + 1.5 * 50_000)


# ---------- FR-ANL-30: decision support ----------

def test_fr_anl_30_decision_support_flags_late_hiring_layoffs_and_a_smaller_raise(client, paid, scenario, as_person):
    org = paid
    s = scenario(changes=[hire(org, 2, month=0),
                          {"kind": "reduce", "department_id": org.sales_department, "people": 1, "mode": "layoff",
                           "start_month": MONTHS[2]},
                          {"kind": "freeze", "department_id": org.backend, "start_month": MONTHS[1]}])
    messages = [(a["level"], a["message"]) for a in result(client, s["id"])["alerts"]]
    assert any(level == "critical" and "would have needed recruiting" in m for level, m in messages)
    assert any("severance" in m and "notice periods" in m for _l, m in messages)
    as_person(org.executive)
    plan = client.post("/api/analytics/workforce-plans", json={"name": "Raise", "salary_increase_pct": 20}).json()
    client.post(f"/api/analytics/workforce-plans/{plan['id']}/approve")
    as_person(org.hr)
    cheaper = scenario("Smaller raise", salary_increase_pct=10)
    alerts = result(client, cheaper["id"])["alerts"]
    assert any(a["indicator"] == "Pay raise" and "does not measure the size of a raise" in a["message"] for a in alerts)
    assert result(client, cheaper["id"])["impact"]["labor_cost"] < 0


def test_fr_anl_30_the_attrition_model_estimates_behavioural_effects(client, org, support, as_person):  # noqa: F811
    as_person(org.hr)
    train(client)
    dep, _agents = support
    relief = client.post(f"{URL}/simulate", json={"name": "Relief", "changes": [
        {"kind": "hire", "department_id": dep, "people": 6, "start_month": MONTHS[0]}]}).json()
    row = next(r for r in relief["departments"] if r["department_id"] == dep)
    assert row["model_effect"] < 0 and row["overtime"] < row["baseline_overtime"]  # less overtime, fewer exits
    assert row["attrition"] < row["baseline_attrition"] and "understaffed" not in row["flags"]
    assert relief["method"]["model"] is True
    assert any(n.startswith("model: voluntary attrition") for c in relief["changes"] for n in c["notes"])
    freeze = client.post(f"{URL}/simulate", json={"name": "Freeze", "changes": [
        {"kind": "freeze", "department_id": dep, "start_month": MONTHS[0]}]}).json()
    row = next(r for r in freeze["departments"] if r["department_id"] == dep)
    assert row["model_effect"] > 0 and "attrition_up" in row["flags"]


# ---------- FR-ANL-31: comparison ----------

def test_fr_anl_31_scenarios_are_compared_with_the_best_value_marked(client, paid, scenario):
    org = paid
    grow = scenario("Grow", [hire(org, 2)])
    shrink = scenario("Shrink", [{"kind": "reduce", "department_id": org.backend, "people": 2, "mode": "attrition",
                                  "start_month": MONTHS[1]}])
    data = client.get(f"{URL}/compare", params={"ids": [grow["id"], shrink["id"]]}).json()
    rows = {r["name"]: r for r in data["rows"]}
    assert list(rows) == ["Plan without changes", "Grow", "Shrink"]
    assert rows["Grow"]["headcount_end"] == 12 and rows["Shrink"]["headcount_end"] == 10
    assert "total_cost" in rows["Shrink"]["best"] and "net" in rows["Shrink"]["best"]
    assert rows["Grow"]["net"] < 0
    assert client.get(f"{URL}/compare", params={"ids": [999]}).status_code == 404
    assert client.get(f"{URL}/compare", params={"ids": list(range(1, 8))}).status_code == 422


# ---------- NFR-PRV-11: who sees what ----------

def test_nfr_prv_11_only_hr_and_executives_see_aggregates_without_names(client, paid, scenario, as_person, make_user,
                                                                         login):
    org = paid
    s = scenario(changes=[hire(org), {"kind": "pay_equity", "department_id": org.sales_department, "percent": 0,
                                      "start_month": MONTHS[1]}])
    data = result(client, s["id"])
    text = json.dumps(data)
    for name in ("Lena", "Ada", "Selin", "Sinan"):
        assert name not in text
    sales = next(r for r in data["departments"] if r["department_id"] == org.sales_department)
    assert sales["suppressed"] and sales["cost"] is None and sales["overtime"] is None  # 3 people < 5
    as_person(org.executive)
    assert client.get(f"{URL}/{s['id']}/result").status_code == 200
    for person in (org.lead, org.devs[0]):  # a manager and an employee
        as_person(person)
        assert client.get(URL).status_code == 403
        assert client.post(f"{URL}/simulate", json={"name": "X"}).status_code == 403
    as_person(org.hr)
    response = client.get(f"{URL}/{s['id']}/result.csv")
    assert response.status_code == 200 and "Backend growth" in response.text and "Ada" not in response.text


def test_nfr_prv_11_exports_are_audited(client, paid, scenario, db):
    s = scenario(changes=[hire(paid)])
    client.get(f"{URL}/{s['id']}/result.csv")
    assert db.query(AuditLog).filter_by(action="analytics.scenario_exported").count() == 1


# ---------- NFR-MOD-07: business rules in configuration ----------

def test_nfr_mod_07_hiring_and_severance_costs_are_configurable(client, paid, scenario, settings):
    org = paid
    settings.analytics.scenarios.hiring_cost_months = 1
    settings.analytics.scenarios.severance_months = 6
    s = scenario(changes=[hire(org, 2), {"kind": "reduce", "department_id": org.sales_department, "people": 1,
                                         "mode": "layoff", "start_month": MONTHS[1]}])
    costs = {c["key"]: c["scenario"] for c in result(client, s["id"])["costs"]}
    assert costs["hiring"] == pytest.approx(2 * 50_000)
    assert costs["severance"] == pytest.approx(6 * 50_000)
    settings.analytics.scenarios.max_changes = 1
    assert client.put(f"{URL}/{s['id']}", json={"name": "Backend growth", "changes": [hire(org), hire(org)]}) \
        .status_code == 422


def _text(label: str) -> str:
    year, month = label.split("-")
    return f"{['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][int(month) - 1]} {year}"

