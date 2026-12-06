"""HR analytics dashboard (FR-ANL-01…08) and its privacy and configuration rules (NFR-PRV-08, NFR-MOD-03)."""

import json
from datetime import date, datetime, time, timedelta, timezone

from app.analytics.dashboard import kpis
from app.platform.audit.models import AuditLog
from app.talent.recruitment.models import Application, JobRequisition
from tests.analytics.conftest import PASSWORD, last_month, workdays

PDF = b"%PDF-1.4 test cv"


def terminate(client, person, day, reason="Better offer elsewhere"):
    response = client.post(f"/api/employees/{person.employee_id}/terminate",
                           json={"termination_date": str(day), "reason": reason})
    assert response.status_code == 200, response.text


def contracts_and_payroll(client, org, as_person, month, approve=True):
    """A 50,000 monthly salary for everyone, then a payroll run for ``month``."""
    as_person(org.hr)
    for person in org.everyone:
        response = client.post(f"/api/employees/{person.employee_id}/contracts", json={
            "contract_type": "permanent", "start_date": str(org.hired), "salary": "50000.00"})
        assert response.status_code == 201, response.text
    as_person(org.payroll)
    run = client.post("/api/payroll/runs", json={"year": month[0], "month": month[1]}).json()
    if approve:
        assert client.post(f"/api/payroll/runs/{run['id']}/approve").status_code == 200
    return run


# ---------- FR-ANL-01: access and scope ----------

def test_fr_anl_01_hr_and_executives_see_the_company_managers_their_organization(client, org, as_person, dashboard,
                                                                                    make_user, login):
    as_person(org.hr)
    company = dashboard()
    assert (company["scope"]["label"], company["scope"]["employees"], company["scope"]["can_see_costs"]) == \
        ("Whole company", 10, True)
    assert len(company["period"]["months"]) == 12 and company["period"]["months"][-1] == kpis.label(last_month())
    assert [k["key"] for k in company["kpis"]] == ["headcount", "turnover", "absenteeism", "time_to_hire",
                                                   "labor_cost", "revenue_per_employee"]
    as_person(org.executive)
    assert dashboard()["scope"]["employees"] == 10

    as_person(org.lead)  # a manager: own organization, no labor costs or revenue
    mine = dashboard()
    assert (mine["scope"]["label"], mine["scope"]["manager_scope"], mine["scope"]["employees"]) == \
        ("Your organization", True, 6)
    assert mine["labor_cost"] is None and mine["scope"]["can_see_costs"] is False
    assert not {"labor_cost", "revenue_per_employee"} & {k["key"] for k in mine["kpis"]}

    for person in (org.devs[0], org.payroll):  # employees and payroll specialists have no access
        as_person(person)
        assert client.get("/api/analytics/dashboard").status_code == 403
    make_user("boss@company.com", "employee", "manager")  # a manager without reports
    as_person(org.hr)
    client.post("/api/employees", json={"first_name": "Boss", "last_name": "Test", "email": "boss@company.com",
                                        "position_id": org.sales_position, "hire_date": str(org.hired)})
    login("boss@company.com")
    assert client.get("/api/analytics/dashboard").status_code == 403
    client.post("/api/auth/register", json={"email": "cand@mail.com", "full_name": "Can Aday", "password": PASSWORD})
    assert client.get("/api/analytics/dashboard").status_code == 403  # candidates
    as_person(org.hr)
    assert client.get("/api/analytics/dashboard", params={"department_id": 999}).status_code == 404
    assert client.get("/api/analytics/dashboard", params={"months": 2}).status_code == 422


# ---------- FR-ANL-02: headcount ----------

def test_fr_anl_02_headcount_planned_seats_hires_and_breakdowns(client, org, as_person, dashboard):
    as_person(org.hr)
    first, _last = kpis.bounds(last_month())
    client.post("/api/employees", json={"first_name": "Nur", "last_name": "Test", "email": "nur@company.com",
                                        "position_id": org.dev_position, "manager_id": org.lead.employee_id,
                                        "hire_date": str(first)})
    d = dashboard()
    h = d["headcount"]
    assert (h["current"], h["planned"], h["vacant"], h["vacancy_rate"]) == (11, 16, 5, 31.2)
    assert (h["hires"], h["exits"], h["net_change"]) == (1, 0, 1)
    assert (d["trend"][-1]["hires"], d["trend"][-1]["headcount"], d["trend"][-2]["headcount"]) == (1, 11, 10)
    assert {b["label"]: b["count"] for b in h["by_tenure"]} == {"Under 1 year": 1, "1–3 years": 10, "3–5 years": 0,
                                                                 "5+ years": 0}
    assert {b["label"]: b["count"] for b in h["by_arrangement"]}["On-site"] == 11
    headcount = next(k for k in d["kpis"] if k["key"] == "headcount")
    assert (headcount["value"], headcount["previous"], headcount["trend"][-1]) == (11, 10, 11)

    engineering = dashboard(department_id=org.engineering)  # a department includes its sub-departments
    assert (engineering["scope"]["label"], engineering["scope"]["employees"]) == ("Engineering with sub-departments", 8)
    assert [(r["name"], r["depth"], r["headcount"]) for r in engineering["departments"]] == \
        [("Engineering", 0, 1), ("Backend", 1, 7)]


# ---------- FR-ANL-03: turnover ----------

def test_fr_anl_03_turnover_retention_and_exit_reasons(client, org, as_person, dashboard):
    as_person(org.hr)
    _first, last = kpis.bounds(last_month())
    terminate(client, org.devs[5], last - timedelta(days=3))
    d = dashboard()
    t = d["turnover"]
    # 1 exit; average headcount 10 for 11 months and 9.5 in the last one.
    assert (t["exits"], t["rate"], t["previous_rate"], t["retention_rate"], t["early_exit_share"]) == \
        (1, 10.0, 0.0, 90.0, 0.0)
    assert t["reasons"] == [{"label": "Better offer elsewhere", "count": 1}]
    assert (d["trend"][-1]["exits"], d["trend"][-1]["turnover_rate"]) == (1, 10.0)
    turnover = next(k for k in d["kpis"] if k["key"] == "turnover")
    assert (turnover["value"], turnover["previous"], turnover["better"], turnover["status"]) == (10.0, 0.0, "down", "ok")
    backend = next(r for r in d["departments"] if r["name"] == "Backend")
    assert (backend["exits"], backend["headcount"]) == (1, 5)


# ---------- FR-ANL-04: absenteeism and overtime ----------

def test_fr_anl_04_absenteeism_counts_sick_leave_and_unexcused_days(client, org, as_person, dashboard, attend, leave):
    month = last_month()
    days = workdays(month)
    sick, missing, holiday, late = org.devs[0], org.devs[1], org.devs[2], org.devs[3]
    leave(sick, "SICK", days[2], days[3], 2)
    leave(holiday, "ANNUAL", days[7], days[7], 1)
    attend(org.everyone, month, skip={(sick.employee_id, days[2]), (sick.employee_id, days[3]),
                                      (missing.employee_id, days[5]), (holiday.employee_id, days[7])},
           hours={(late.employee_id, days[0]): 10})

    as_person(org.hr)
    d = dashboard()
    expected = 10 * len(days) - 1  # the annual leave day is planned, not expected
    a = d["absence"]
    assert (a["expected_days"], a["absence_leave_days"], a["unexcused_days"], a["planned_leave_days"]) == \
        (expected, 2, 1, 1)
    assert a["rate"] == round(100 * 3 / expected, 2) and a["overtime_hours"] == 2.0
    assert d["trend"][-1]["absenteeism_rate"] == a["rate"]
    assert d["trend"][-2]["absenteeism_rate"] is None  # no attendance recorded that month: no rate
    assert d["productivity"]["overtime_per_employee"] == 0.2
    backend = next(r for r in d["departments"] if r["name"] == "Backend")
    assert backend["absenteeism_rate"] == round(100 * 3 / (6 * len(days) - 1), 2)
    absenteeism = next(k for k in d["kpis"] if k["key"] == "absenteeism")
    assert (absenteeism["value"], absenteeism["target"], absenteeism["status"]) == (a["rate"], 3.5, "ok")


# ---------- FR-ANL-05: recruitment ----------

def test_fr_anl_05_recruitment_funnel_time_to_hire_and_open_requisitions(client, org, as_person, dashboard, make_user,
                                                                        login, db):
    make_user("rita@hrm.local", "recruiter")
    as_person(org.lead)
    requisition = lambda seats: client.post("/api/requisitions", json={  # noqa: E731
        "position_id": org.dev_position, "seats": seats, "reason": "Growth"}).json()["id"]
    filled, still_open = requisition(1), requisition(2)
    requisition(1)  # stays pending
    as_person(org.hr)
    for req in (filled, still_open):
        assert client.post(f"/api/requisitions/{req}/approve", json={}).status_code == 200
    login("rita@hrm.local")
    posting = client.post(f"/api/requisitions/{filled}/posting", json={
        "description": "Build our APIs.", "location": "Ankara", "visibility": "external"}).json()["id"]
    apps = []
    for email in ("cem@mail.com", "can@mail.com"):
        client.post("/api/auth/register", json={"email": email, "full_name": "Cem Aday", "password": PASSWORD})
        response = client.post(f"/api/careers/postings/{posting}/apply", files={"cv": ("cv.pdf", PDF, "application/pdf")},
                               data={"skills": json.dumps([]), "phone": "+90 555 123 4567"})
        assert response.status_code == 201, response.text
        apps.append(response.json()["id"])
    login("rita@hrm.local")
    for stage in ("screening", "interview", "offer"):
        client.post(f"/api/applications/{apps[0]}/stage", json={"stage": stage})
    client.post(f"/api/applications/{apps[1]}/stage", json={"stage": "screening"})
    client.post(f"/api/applications/{apps[1]}/stage", json={"stage": "rejected", "note": "Not a fit"})
    hired = client.post(f"/api/applications/{apps[0]}/hire", json={"start_date": str(date.today() + timedelta(days=7))})
    assert hired.status_code == 201, hired.text

    # Move the story into last month: applied on day 2, offer accepted on day 12, approved on day 1.
    first, _last = kpis.bounds(last_month())
    at = lambda day, hour=10: datetime.combine(first + timedelta(days=day), time(hour), tzinfo=timezone.utc)  # noqa: E731
    for app_id, applied, decided in ((apps[0], at(1), at(11)), (apps[1], at(2), at(5))):
        application = db.get(Application, app_id)
        application.created_at, application.stage_changed_at = applied, decided
    db.get(JobRequisition, filled).decided_at = at(0, 0)
    db.commit()

    as_person(org.hr)
    r = dashboard()["recruitment"]
    assert (r["applications"], r["hires"], r["time_to_hire_days"], r["time_to_fill_days"]) == (2, 1, 10.0, 11.0)
    assert (r["internal_hire_share"], r["applications_per_hire"]) == (0.0, 2.0)
    assert [(f["stage"], f["count"], f["rate"]) for f in r["funnel"]] == [
        ("Applied", 2, 100.0), ("Screening", 2, 100.0), ("Interview", 1, 50.0), ("Offer", 1, 50.0), ("Hired", 1, 50.0)]
    assert (r["open_requisitions"], r["open_seats"], r["pending_requisitions"]) == (1, 2, 1)
    d = dashboard()
    assert (d["trend"][-1]["applications"], d["trend"][-1]["recruitment_hires"]) == (2, 1)
    sales = dashboard(department_id=org.sales_department)["recruitment"]  # the jobs are in Backend
    assert (sales["applications"], sales["open_requisitions"]) == (0, 0)


# ---------- FR-ANL-06: labor costs ----------

def test_fr_anl_06_labor_costs_come_from_approved_payroll_runs(client, org, as_person, dashboard):
    month = last_month()
    run = contracts_and_payroll(client, org, as_person, month)
    as_person(org.payroll)  # the run of the month before stays a draft
    draft = kpis.previous(month)
    assert client.post("/api/payroll/runs", json={"year": draft[0], "month": draft[1]}).status_code == 201

    as_person(org.hr)
    d = dashboard()
    labor = d["labor_cost"]
    assert float(run["total_gross"]) == 500000.0
    assert (labor["month"], labor["total"], labor["per_employee"], labor["overtime_share"]) == \
        (kpis.label(month), 500000.0, 50000.0, 0.0)
    assert d["trend"][-1]["labor_cost"] == 500000.0 and d["trend"][-2]["labor_cost"] is None  # drafts do not count
    assert next(k for k in d["kpis"] if k["key"] == "labor_cost")["value"] == 500000.0
    # Engineering (1 person) and Sales (3 people) are below the minimum group size: their pay is hidden.
    assert [(c["name"], c["per_employee"], c["suppressed"]) for c in labor["by_department"]] == \
        [("Backend", 50000.0, False), ("Engineering", None, True), ("Sales", None, True)]

    sales = dashboard(department_id=org.sales_department)
    assert sales["labor_cost"]["suppressed"] and sales["labor_cost"]["total"] is None
    as_person(org.lead)
    assert dashboard()["labor_cost"] is None


# ---------- FR-ANL-07: productivity and business figures ----------

def test_fr_anl_07_business_figures_give_revenue_per_employee(client, org, as_person, dashboard, db):
    month = last_month()
    contracts_and_payroll(client, org, as_person, month)
    url = f"/api/analytics/business-figures/{month[0]}/{month[1]}"
    for person in (org.devs[0], org.lead):  # revenue is for HR and executives only
        as_person(person)
        assert client.put(url, json={"revenue": "2000000"}).status_code == 403
    as_person(org.executive)
    saved = client.put(url, json={"revenue": "2000000", "note": "From finance"})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["updated_by_name"], saved.json()["note"]) == ("Ceo", "From finance")
    today = date.today()
    assert client.put(f"/api/analytics/business-figures/{today.year}/{today.month}",
                      json={"revenue": "1"}).status_code == 422  # the month has not ended
    assert client.put(f"/api/analytics/business-figures/{today.year}/13", json={"revenue": "1"}).status_code == 422
    assert db.query(AuditLog).filter_by(action="business_figure.saved").count() == 1

    as_person(org.hr)
    d = dashboard()
    p = d["productivity"]
    # Only last month has a figure: 2,000,000 a month for 10 people, as a yearly rate.
    assert (p["revenue_per_employee"], p["labor_cost_to_revenue"], p["revenue_month"]) == \
        (2400000.0, 25.0, kpis.label(month))
    assert d["trend"][-1]["revenue_per_employee"] == 200000.0
    assert next(k for k in d["kpis"] if k["key"] == "revenue_per_employee")["value"] == 2400000.0
    engineering = dashboard(department_id=org.engineering)
    assert engineering["productivity"]["company_only"] and engineering["productivity"]["revenue_per_employee"] is None
    assert "revenue_per_employee" not in {k["key"] for k in engineering["kpis"]}

    assert [f["revenue"] for f in client.get("/api/analytics/business-figures").json()] == ["2000000.00"]
    assert client.delete(url).status_code == 204
    assert client.get("/api/analytics/business-figures").json() == []


# ---------- FR-ANL-08: targets, alerts and export ----------

def test_fr_anl_08_indicators_above_target_raise_alerts(client, org, as_person, dashboard, settings):
    settings.analytics.targets.turnover_rate = 5.0
    as_person(org.hr)
    _first, last = kpis.bounds(last_month())
    terminate(client, org.devs[5], last - timedelta(days=3))
    d = dashboard()
    turnover = next(k for k in d["kpis"] if k["key"] == "turnover")
    assert (turnover["status"], turnover["target"]) == ("critical", 5.0)  # 10 % is more than 25 % above 5 %
    assert d["alerts"][0] == {"level": "critical", "indicator": "Turnover", "department_id": None,
                              "message": "Turnover is 10 % over the last 12 months (target 5 %)"}
    backend = next(r for r in d["departments"] if r["name"] == "Backend")
    assert "turnover" in backend["flags"]
    assert any(a["department_id"] == org.backend and a["message"].startswith("Backend: turnover") for a in d["alerts"])
    assert d["targets"]["turnover_rate"] == 5.0


def test_fr_anl_08_dashboard_export_as_csv_is_audited(client, org, as_person, db):
    as_person(org.hr)
    response = client.get("/api/analytics/dashboard.csv", params={"months": 6})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    lines = response.text.splitlines()
    assert lines[0].startswith("HR dashboard,Whole company") and lines[2].startswith("indicator,value")
    assert any(line.startswith("month,headcount") for line in lines)
    assert any(line.startswith(f"{kpis.label(last_month())},10,") for line in lines)
    assert db.query(AuditLog).filter_by(action="analytics.dashboard_exported").count() == 1


# ---------- NFR-PRV-08: only aggregates, small groups hidden ----------

def test_nfr_prv_08_small_groups_are_hidden_and_no_person_is_named(client, org, as_person, dashboard, attend):
    attend(org.everyone, last_month())
    as_person(org.hr)
    sales = dashboard(department_id=org.sales_department)  # three people, fewer than 5
    assert sales["headcount"]["current"] == 3  # headcount is not sensitive
    assert sales["absence"]["suppressed"] and sales["absence"]["rate"] is None
    assert sales["headcount"]["by_age"] == [] and sales["headcount"]["average_age"] is None
    assert next(k for k in sales["kpis"] if k["key"] == "absenteeism")["suppressed"]
    assert all(p["absenteeism_rate"] is None and p["labor_cost"] is None for p in sales["trend"])
    row = sales["departments"][0]
    assert row["suppressed"] and row["absenteeism_rate"] is None and row["average_rating"] is None

    company = client.get("/api/analytics/dashboard").text
    for person in org.everyone:  # no names or emails anywhere in the response
        assert person.email not in company and person.email.split("@")[0].title() not in company


# ---------- NFR-MOD-03: configuration ----------

def test_nfr_mod_03_group_size_trend_length_and_absence_types_are_configurable(client, org, as_person, dashboard,
                                                                               settings, attend, leave):
    month = last_month()
    days = workdays(month)
    leave(org.sales[0], "UNPAID", days[1], days[1], 1)
    attend(org.everyone, month, skip={(org.sales[0].employee_id, days[1])})
    as_person(org.hr)
    assert dashboard(department_id=org.sales_department)["absence"]["suppressed"]

    settings.analytics.min_group_size = 3
    settings.analytics.trend_months = 6
    sales = dashboard(department_id=org.sales_department)
    assert not sales["absence"]["suppressed"]
    assert (sales["absence"]["planned_leave_days"], sales["absence"]["absence_leave_days"]) == (1, 0)
    assert len(sales["period"]["months"]) == 6 and len(sales["trend"]) == 6
    assert len(dashboard(months=24)["trend"]) == 24

    settings.analytics.absence_leave_codes = ["SICK", "UNPAID"]  # unpaid leave now counts as absence
    sales = dashboard(department_id=org.sales_department)
    assert (sales["absence"]["planned_leave_days"], sales["absence"]["absence_leave_days"]) == (0, 1)
    assert sales["absence"]["rate"] == round(100 / (3 * len(days)), 2)
