"""Workforce planning & forecasting (FR-ANL-09…14) and its privacy and configuration rules
(NFR-PRV-08, NFR-MOD-04).

The fixture company (``org``) was founded two years ago and nobody has left, so attrition is
zero and every projection below can be checked by hand.
"""

from datetime import date, timedelta

import pytest

from app.analytics.dashboard import kpis
from app.analytics.planning import forecast as fc
from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification
from tests.analytics.conftest import PASSWORD, last_month, workdays
from tests.analytics.test_dashboard import contracts_and_payroll, terminate

FLAT = {"revenue_growth_pct": 0, "productivity_change_pct": 0}


def future(count=12):
    return fc.next_months(date.today(), count)


@pytest.fixture
def plans(client):
    def _create(name="Plan 2027", **fields):
        response = client.post("/api/analytics/workforce-plans", json={"name": name, **fields})
        assert response.status_code == 201, response.text
        return response.json()
    return _create


@pytest.fixture
def forecast(client):
    def _get(**params):
        response = client.get("/api/analytics/forecast", params=params)
        assert response.status_code == 200, response.text
        return response.json()
    return _get


def approved(client, as_person, org, plan):
    as_person(org.executive)
    response = client.post(f"/api/analytics/workforce-plans/{plan['id']}/approve")
    assert response.status_code == 200, response.text
    return response.json()


# ---------- FR-ANL-09: workforce plans ----------

def test_fr_anl_09_plans_are_drafted_approved_by_an_executive_and_locked(client, org, as_person, plans, db):
    as_person(org.hr)
    first = plans("Plan 2027", revenue_growth_pct=12, productivity_change_pct=5, salary_increase_pct=20,
                  salary_increase_month=1, targets=[{"department_id": org.backend, "headcount": 9}])
    assert (first["status"], first["created_by_name"], first["targets"]) == (
        "draft", "Hr", [{"department_id": org.backend, "department_name": "Backend", "headcount": 9, "current": 6}])
    url = "/api/analytics/workforce-plans"
    assert client.post(url, json={"name": "plan 2027"}).status_code == 409  # names are unique (any case)
    assert client.post(url, json={"name": "X", "targets": [{"department_id": 999, "headcount": 1}]}).status_code == 404
    twice = [{"department_id": org.backend, "headcount": 1}, {"department_id": org.backend, "headcount": 2}]
    assert client.post(url, json={"name": "X", "targets": twice}).status_code == 422
    assert client.post(url, json={"name": "X", "horizon_months": 36}).status_code == 422
    edited = client.put(f"{url}/{first['id']}", json={"name": "Plan 2027", "revenue_growth_pct": 15})
    assert edited.status_code == 200 and edited.json()["revenue_growth_pct"] == 15 and edited.json()["targets"] == []
    assert client.post(f"{url}/{first['id']}/approve").status_code == 403  # HR prepares, executives approve

    plan = approved(client, as_person, org, first)
    assert (plan["status"], plan["approved_by_name"]) == ("approved", "Ceo")
    assert client.put(f"{url}/{plan['id']}", json={"name": "Plan 2027"}).status_code == 409  # locked
    assert client.delete(f"{url}/{plan['id']}").status_code == 409
    copy = client.post(f"{url}/{plan['id']}/copy").json()
    assert (copy["name"], copy["status"], copy["revenue_growth_pct"]) == ("Plan 2027 (copy)", "draft", 15)
    approved(client, as_person, org, copy)  # a new approval archives the old plan
    statuses = {p["name"]: p["status"] for p in client.get(url).json()}
    assert statuses == {"Plan 2027 (copy)": "approved", "Plan 2027": "archived"}
    assert client.post(f"{url}/{plan['id']}/approve").status_code == 409  # archived plans stay archived
    assert client.delete(f"{url}/{plan['id']}").status_code == 204

    actions = [a.action for a in db.query(AuditLog).filter(AuditLog.action.like("workforce_plan.%"))]
    assert actions.count("workforce_plan.approved") == 2 and "workforce_plan.deleted" in actions
    # HR learns about the approval; the approving executive gets no notification of their own action.
    titles = [(n.user_id, n.title) for n in db.query(Notification).filter_by(title="Workforce plan approved")]
    assert len(titles) == 2


def test_fr_anl_09_editing_a_draft_keeps_changes_adds_and_drops_targets(client, org, as_person, plans):
    as_person(org.hr)
    plan = plans("Targets", targets=[{"department_id": org.backend, "headcount": 8},
                                     {"department_id": org.sales_department, "headcount": 4}])
    url = f"/api/analytics/workforce-plans/{plan['id']}"
    for targets in ([{"department_id": org.backend, "headcount": 9}, {"department_id": org.engineering, "headcount": 2}],
                    [{"department_id": org.backend, "headcount": 9}]):  # save twice, the same department each time
        response = client.put(url, json={"name": "Targets", "targets": targets})
        assert response.status_code == 200, response.text
        assert {t["department_id"]: t["headcount"] for t in response.json()["targets"]} == \
            {t["department_id"]: t["headcount"] for t in targets}


def test_fr_anl_09_only_hr_and_executives_plan(client, org, as_person, make_user, login):
    make_user("rita@hrm.local", "recruiter")
    for person in (org.lead, org.devs[0], org.payroll):  # managers, employees and payroll specialists
        as_person(person)
        assert client.get("/api/analytics/forecast").status_code == 403
        assert client.get("/api/analytics/workforce-plans").status_code == 403
        assert client.post("/api/analytics/workforce-plans", json={"name": "Mine"}).status_code == 403
    login("rita@hrm.local")
    assert client.get("/api/analytics/forecast").status_code == 403
    client.post("/api/auth/register", json={"email": "cand@mail.com", "full_name": "Can Aday", "password": PASSWORD})
    assert client.get("/api/analytics/forecast").status_code == 403
    as_person(org.executive)
    assert client.get("/api/analytics/forecast").status_code == 200
    assert client.get("/api/analytics/forecast", params={"plan_id": 999}).status_code == 404
    assert client.get("/api/analytics/forecast", params={"horizon": 3}).status_code == 422
    assert client.get("/api/analytics/workforce-plans/headcount-today").json() == {
        str(org.engineering): 1, str(org.backend): 6, str(org.sales_department): 3}


# ---------- FR-ANL-10: supply ----------

def test_fr_anl_10_supply_counts_signed_hires_and_known_exits(client, org, as_person, plans, forecast):
    months = future()
    as_person(org.hr)
    start = date(*months[1], 1)
    client.post("/api/employees", json={"first_name": "Nur", "last_name": "Test", "email": "nur@company.com",
                                        "position_id": org.dev_position, "manager_id": org.lead.employee_id,
                                        "hire_date": str(start)})
    terminate(client, org.devs[0], kpis.bounds(months[2])[1] - timedelta(days=1), "Moving abroad")
    plans("Flat", **FLAT)
    d = forecast(plan_id=client.get("/api/analytics/workforce-plans").json()[0]["id"])

    assert (d["scope"]["employees"], d["assumptions"]["attrition_rate"]) == (10, 0.0)  # nobody left in two years
    points = [p for p in d["months"] if p["forecast"]]
    assert [p["committed_hires"] for p in points[:3]] == [0, 1, 0]
    assert [p["supply"] for p in points[:4]] == [10, 11, 10, 10]  # signed hire joins, known leaver leaves
    assert all(p["supply_low"] <= p["supply"] <= p["supply_high"] for p in points)
    assert [p["headcount"] for p in d["months"] if not p["forecast"]][-1] == 10
    assert len(d["months"]) == 24 and d["forecast_months"][0] == kpis.label(months[0])
    headcount = next(k for k in d["kpis"] if k["key"] == "headcount")
    assert (headcount["value"], headcount["previous"]) == (10, 10)
    assert d["backtest"]["actual"] == 0


# ---------- FR-ANL-11: demand from the business objectives ----------

def test_fr_anl_11_demand_follows_revenue_productivity_and_targets(client, org, as_person, plans, forecast):
    as_person(org.hr)
    plan = plans("Growth", revenue_growth_pct=10, productivity_change_pct=0,
                 targets=[{"department_id": org.backend, "headcount": 9}])
    d = forecast(plan_id=plan["id"])
    assert (d["assumptions"]["basis"], d["assumptions"]["plan_name"], d["assumptions"]["horizon_months"]) == \
        ("plan", "Growth", 12)
    growth = 1.1 ** (17.5 / 12)  # 11 months ahead, from the middle of the history year
    rows = {r["name"]: r for r in d["departments"]}
    assert rows["Sales"]["demand_end"] == round(3 * growth, 1) and rows["Engineering"]["demand_end"] == round(growth, 1)
    assert (rows["Backend"]["target"], rows["Backend"]["demand_end"], rows["Backend"]["new_hires"]) == (9, 9.0, 3.0)
    demand = [p["demand"] for p in d["months"] if p["forecast"]]
    assert demand[-1] == round(4 * growth + 9, 1) and demand[0] < demand[-1]  # a straight line from today
    required = next(k for k in d["kpis"] if k["key"] == "demand")
    assert required["value"] == round(4 * growth + 9)

    engineering = forecast(plan_id=plan["id"], department_id=org.engineering)  # with sub-departments
    assert (engineering["scope"]["label"], engineering["scope"]["employees"]) == ("Engineering with sub-departments", 7)
    assert [r["name"] for r in engineering["departments"]] == ["Engineering", "Backend"]


def test_fr_anl_11_without_a_plan_the_forecast_continues_the_trend(client, org, as_person, plans, forecast):
    as_person(org.hr)
    d = forecast()
    assert d["assumptions"]["basis"] == "trend" and d["assumptions"]["plan_id"] is None
    assert d["recommendations"][-1]["message"].startswith("No approved workforce plan")
    plan = plans("Plan", **FLAT)
    approved(client, as_person, org, plan)
    assert forecast()["assumptions"]["plan_name"] == "Plan"           # the approved plan by default
    assert forecast(trend=True)["assumptions"]["basis"] == "trend"   # or the trend, to compare


# ---------- FR-ANL-12: hiring plan ----------

def test_fr_anl_12_hiring_plan_with_open_seats_lead_time_and_pace(client, org, as_person, plans, forecast):
    as_person(org.lead)
    requisition = client.post("/api/requisitions", json={"position_id": org.dev_position, "seats": 2,
                                                         "reason": "Growth"}).json()["id"]
    as_person(org.hr)
    assert client.post(f"/api/requisitions/{requisition}/approve", json={}).status_code == 200
    plan = plans("Backend grows", **FLAT, targets=[{"department_id": org.backend, "headcount": 12}])
    d = forecast(plan_id=plan["id"])
    backend = next(r for r in d["departments"] if r["name"] == "Backend")
    months = future()
    assert (backend["new_hires"], backend["open_seats"], backend["uncovered_hires"]) == (6.0, 2, 4.0)
    assert (backend["hires_per_month"], backend["past_hires_per_month"]) == (0.5, 0.0)
    # Six hires over 12 months: the open seats cover the first two, recruiting for the 3rd must start
    # one lead time (45 days without recruitment history) before the month it is due.
    assert backend["start_recruiting_by"] == str(date(*months[4], 1) - timedelta(days=45))
    assert d["assumptions"]["lead_time_days"] == 45
    assert backend["flags"] == ["gap", "pace", "seats"]  # the hires due within the lead time are covered: no "late"
    assert backend["planned_seats"] == 10
    messages = [a["message"] for a in d["recommendations"] if a["department_id"] == org.backend]
    assert any("Backend needs 12 people but has 10 planned seats" in m for m in messages)
    assert any(m.startswith("Backend must hire 0.5 a month") for m in messages)
    hires = next(k for k in d["kpis"] if k["key"] == "new_hires")
    assert (hires["value"], hires["note"]) == (6, "0 already signed · 2 open seats")


# ---------- FR-ANL-13: capacity ----------

def test_fr_anl_13_capacity_uses_last_years_availability_and_overtime(client, org, as_person, plans, forecast,
                                                                    attend, leave):
    month = last_month()
    days = workdays(month)
    sick = org.devs[0]
    leave(sick, "SICK", days[2], days[3], 2)
    attend(org.everyone, month, skip={(sick.employee_id, days[2]), (sick.employee_id, days[3])},
           hours={(dev.employee_id, day): 10 for dev in org.devs for day in days})
    as_person(org.hr)
    d = forecast(plan_id=plans("Flat", **FLAT)["id"])
    points = [p for p in d["months"] if p["forecast"]]
    same_month = points[-1]  # twelve months after last month
    assert same_month["month"][5:] == kpis.label(month)[5:]
    assert same_month["available_fte"] == round(10 * (1 - 2 / (10 * len(days))), 1)
    assert points[0]["available_fte"] == points[0]["plan"] == 10  # no leave in that month last year
    assert same_month["capacity_hours"] == pytest.approx(same_month["available_fte"] * len(workdays(
        (int(same_month["month"][:4]), int(same_month["month"][5:])))) * 8, abs=10)
    assert 99 < d["assumptions"]["availability"] < 100
    backend = next(r for r in d["departments"] if r["name"] == "Backend")
    # Six developers with 2 hours of overtime a day (one of them two days off): about 1.5 full-time people.
    assert backend["overtime_fte"] == round((12 * len(days) - 4) / (8 * len(days)), 1)
    assert "overtime" in backend["flags"]


# ---------- FR-ANL-14: personnel costs and revenue ----------

def test_fr_anl_14_cost_forecast_with_raise_and_revenue_share(client, org, as_person, plans, forecast, db):
    month = last_month()
    contracts_and_payroll(client, org, as_person, month)
    as_person(org.executive)
    assert client.put(f"/api/analytics/business-figures/{month[0]}/{month[1]}",
                      json={"revenue": "2000000"}).status_code == 200
    months = future()
    plan = plans("Raise", **FLAT, salary_increase_pct=10, salary_increase_month=months[1][1])
    d = forecast(plan_id=plan["id"])
    points = [p for p in d["months"] if p["forecast"]]
    assert (points[0]["labor_cost"], points[1]["labor_cost"]) == (500000.0, 550000.0)  # 10 × 50,000, then +10 %
    assert points[0]["labor_cost_no_hiring"] == 500000.0
    assert (points[0]["revenue"], points[0]["labor_cost_share"], points[1]["labor_cost_share"]) == \
        (2000000.0, 25.0, 27.5)
    assert d["assumptions"]["cost_per_head"] == 50000.0
    past = [p for p in d["months"] if not p["forecast"]]
    assert (past[-1]["labor_cost"], past[-1]["labor_cost_share"]) == (500000.0, 25.0)
    cost = next(k for k in d["kpis"] if k["key"] == "labor_cost")
    assert cost["value"] == 500000 + 11 * 550000
    assert cost["previous"] is None  # one paid month is too little to compare a year with
    assert next(k for k in d["kpis"] if k["key"] == "cost_share")["value"] == round(
        100 * cost["value"] / 24_000_000, 1)

    sales = forecast(plan_id=plan["id"], department_id=org.sales_department)  # 3 people: pay is hidden
    assert next(k for k in sales["kpis"] if k["key"] == "labor_cost")["suppressed"]
    assert all(p["labor_cost"] is None and p["revenue"] is None for p in sales["months"])
    assert sales["departments"][0]["cost_per_head"] is None and sales["departments"][0]["suppressed"]
    assert sales["assumptions"]["availability"] is None

    response = client.get("/api/analytics/forecast.csv", params={"plan_id": plan["id"]})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    lines = response.text.splitlines()
    assert lines[0].startswith("Workforce forecast,Whole company") and "Raise" in lines[1]
    assert any(line.startswith(f"{kpis.label(months[1])},True,") and "550000" in line for line in lines)
    assert db.query(AuditLog).filter_by(action="analytics.forecast_exported").count() == 1


# ---------- NFR-PRV-08: aggregates only ----------

def test_nfr_prv_08_the_forecast_names_nobody(client, org, as_person, forecast):
    as_person(org.hr)
    text = client.get("/api/analytics/forecast").text
    for person in org.everyone:
        assert person.email not in text and person.email.split("@")[0].title() not in text
    assert forecast()["recommendations"]  # but still says what to do


# ---------- NFR-MOD-04: configuration ----------

def test_nfr_mod_04_horizon_interval_and_shrinkage_are_configurable(client, org, as_person, forecast, settings):
    as_person(org.hr)
    _first, last = kpis.bounds(last_month())
    terminate(client, org.sales[0], last - timedelta(days=3))
    settings.analytics.planning.horizon_months = 6
    d = forecast()
    assert len(d["forecast_months"]) == 6 and d["assumptions"]["horizon_months"] == 6
    narrow = next(p for p in reversed(d["months"]) if p["forecast"])
    settings.analytics.planning.interval_z = 2.58
    wide = next(p for p in reversed(forecast()["months"]) if p["forecast"])
    assert wide["supply_high"] - wide["supply_low"] > narrow["supply_high"] - narrow["supply_low"] > 0
    assert forecast()["assumptions"]["interval"] == 99.0

    sales = lambda: next(r for r in forecast()["departments"] if r["name"] == "Sales")  # noqa: E731
    pulled = sales()["attrition_rate"]
    settings.analytics.planning.shrinkage_person_months = 0  # one exit of three people: their own, high rate
    assert sales()["attrition_rate"] > pulled
    assert len(forecast(horizon=24)["forecast_months"]) == 24
