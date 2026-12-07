"""Skills & talent intelligence (FR-ANL-21…26) and its privacy and configuration rules (NFR-PRV-08,
NFR-PRV-10, NFR-MOD-06).

The fixture company (``org``) gets a competency catalog. Developers need Python 3 and SQL 2, the Engineering
Lead needs Python 4 and Cloud 3, sales representatives Negotiation 3. Levels of the six developers:

    Ada  Python 4, SQL 3        Bora    Python 3, SQL 2        Cem    Python 2, SQL 2
    Deniz Python 1, SQL 1       Ece     Python 5, SQL 3, Cloud 4          Fikret Python 3, SQL 1

Lena (the lead) has Python 4 and Cloud 3; the three sales people Negotiation 2 (a group under 5).
"""

from datetime import date, timedelta

import pytest

from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification

LEVELS = {"Ada": {"Python": 4, "SQL": 3}, "Bora": {"Python": 3, "SQL": 2}, "Cem": {"Python": 2, "SQL": 2},
          "Deniz": {"Python": 1, "SQL": 1}, "Ece": {"Python": 5, "SQL": 3, "Cloud": 4},
          "Fikret": {"Python": 3, "SQL": 1}}


@pytest.fixture
def skills(client, org, as_person):
    as_person(org.hr)
    ids = {name: client.post("/api/competencies", json={"name": name, "category": category}).json()["id"]
           for name, category in [("Python", "Technical"), ("SQL", "Technical"), ("Cloud", "Technical"),
                                  ("Negotiation", "Business")]}
    lead_position = client.get(f"/api/employees/{org.lead.employee_id}").json()["position_id"]

    def require(position, levels):
        r = client.put(f"/api/competencies/positions/{position}",
                       json={"items": [{"competency_id": ids[n], "level": lvl} for n, lvl in levels.items()]})
        assert r.status_code == 200, r.text

    def assess(person, levels):
        r = client.put(f"/api/competencies/employees/{person.employee_id}",
                       json={"items": [{"competency_id": ids[n], "level": lvl} for n, lvl in levels.items()]})
        assert r.status_code == 200, r.text

    require(org.dev_position, {"Python": 3, "SQL": 2})
    require(lead_position, {"Python": 4, "Cloud": 3})
    require(org.sales_position, {"Negotiation": 3})
    for dev in org.devs:
        assess(dev, LEVELS[dev.email.split("@")[0].title()])
    assess(org.lead, {"Python": 4, "Cloud": 3})
    for s in org.sales:
        assess(s, {"Negotiation": 2})
    program = client.post("/api/trainings", json={"title": "Python boost", "capacity": 5,
                                                  "competencies": [{"competency_id": ids["Python"], "level_gained": 3}]})
    assert program.status_code == 201, program.text
    return {"ids": ids, "lead_position": lead_position, "program": program.json()["id"]}


def dev(org, name):
    return next(d for d in org.devs if d.email.startswith(name.lower()))


def overview(client, **params):
    r = client.get("/api/analytics/skills", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def row(d, name):
    return next(r for r in d["competencies"] if r["name"] == name)


# ---------- FR-ANL-21: coverage of the required levels ----------

def test_fr_anl_21_overview_shows_readiness_heatmap_and_departments(client, org, skills, as_person):
    as_person(org.hr)
    d = overview(client)
    assert d["scope"]["label"] == "Whole company" and d["data"]["assessed"] == 10 and d["data"]["people"] == 10
    assert [k["key"] for k in d["kpis"]] == ["readiness", "gap_people", "shortages", "thin_bench", "experts_at_risk",
                                             "targets"]
    readiness = d["kpis"][0]
    assert readiness["unit"] == "%" and readiness["target"] == 85 and readiness["status"] in ("ok", "warning", "critical")
    gaps = next(k for k in d["kpis"] if k["key"] == "gap_people")
    assert gaps["value"] == 6  # Cem, Deniz, Fikret and the three sales people
    columns = [c["name"] for c in d["heatmap"]["columns"]]
    assert columns == ["Negotiation", "Cloud", "Python", "SQL"]  # by category, then name
    backend = next(r for r in d["heatmap"]["rows"] if r["name"] == "Backend")
    python, sql = backend["cells"][columns.index("Python")], backend["cells"][columns.index("SQL")]
    assert (python["needed"], python["met"], python["coverage"], python["gap_levels"]) == (6, 4, 66.7, 3)
    assert (sql["met"], sql["coverage"]) == (4, 66.7) and backend["cells"][columns.index("Cloud")] is None
    sales = next(r for r in d["heatmap"]["rows"] if r["name"] == "Sales")
    assert sales["cells"][0]["suppressed"] and sales["cells"][0]["coverage"] is None  # 3 people (NFR-PRV-08)
    departments = {r["name"]: r for r in d["departments"]}
    assert departments["Backend"]["fully_ready"] == 50.0 and departments["Backend"]["top_gap"] in ("Python", "SQL")
    assert departments["Sales"]["suppressed"] and departments["Sales"]["readiness"] is None
    # A department with its sub-departments
    eng = overview(client, department_id=org.engineering)
    assert eng["scope"]["label"] == "Engineering with sub-departments" and eng["scope"]["employees"] == 7


# ---------- FR-ANL-22: organizational gaps, risks and development ----------

def test_fr_anl_22_shortages_thin_bench_and_recommended_development(client, org, skills, as_person):
    as_person(org.hr)
    d = overview(client)
    python = row(d, "Python")
    assert (python["needed"], python["met"], python["coverage"], python["gap_levels"], python["experts"]) == \
        (7, 5, 71.4, 3, 3)
    assert "shortage" in python["flags"] and python["trainings"] == ["Python boost"]
    cloud = row(d, "Cloud")
    assert cloud["experts"] == 1 and "thin_bench" in cloud["flags"]  # Ece only
    sql = row(d, "SQL")
    assert "no_training" in sql["flags"] and sql["gap_people"] == 2
    kinds = {r["kind"]: r for r in d["recommendations"]}
    assert kinds["training"]["program_id"] == skills["program"] and kinds["training"]["impact"] == 3
    assert any(r["kind"] == "new_program" and r["competency_id"] == skills["ids"]["SQL"] for r in d["recommendations"])
    assert any(r["kind"] == "mentoring" and r["competency_id"] == skills["ids"]["Python"] for r in d["recommendations"])
    impact = next(t for t in d["trainings"] if t["program_id"] == skills["program"])
    assert (impact["gap_levels"], impact["people"], impact["develops"]) == (3, 2, ["Python → 3"])
    messages = " ".join(a["message"] for a in d["alerts"])
    assert "Python: 71.4 % of the 7 people" in messages and "Cloud: only one expert" in messages
    # Enrolled people count as in training and are not counted again in the impact.
    cem = dev(org, "Cem")
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": cem.email, "password": cem.password})
    enrollment = client.post(f"/api/trainings/{skills['program']}/enroll", json={}).json()
    as_person(org.lead)
    assert client.post(f"/api/enrollments/{enrollment['id']}/approve", json={}).status_code == 200
    as_person(org.hr)
    d = overview(client)
    assert row(d, "Python")["in_training"] == 1
    impact = next(t for t in d["trainings"] if t["program_id"] == skills["program"])
    assert (impact["gap_levels"], impact["people"], impact["enrolled"]) == (2, 1, 1)
    detail = client.get(f"/api/analytics/skills/competencies/{skills['ids']['Python']}").json()
    assert [l["everyone"] for l in detail["distribution"]] == [1, 1, 2, 2, 1]
    assert {p["full_name"].split()[0] for p in detail["experts"]} == {"Ada", "Ece", "Lena"}
    assert detail["furthest_below"][0]["full_name"].startswith("Deniz")


# ---------- FR-ANL-23: matching people with roles ----------

def test_fr_anl_23_bench_of_roles_and_ranked_matches(client, org, skills, as_person):
    as_person(org.hr)
    roles = client.get("/api/analytics/skills/roles", params={"only": "all"}).json()
    lead = next(b for b in roles if b["position_id"] == skills["lead_position"])
    assert (lead["requirements"], lead["candidates"], lead["ready_now"], lead["best_readiness"]) == (2, 9, 1, 100)
    m = client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").json()
    assert m["scope_label"] == "Everyone in the company" and m["total"] == 9
    first, second = m["items"][:2]
    assert (first["full_name"].split()[0], first["readiness"], first["band"], first["gaps"]) == ("Ece", 100, "ready_now", [])
    assert second["full_name"].startswith("Ada") and second["readiness"] == 50
    assert second["gaps"] == [{"competency_id": skills["ids"]["Cloud"], "name": "Cloud", "required": 3, "current": 0}]
    assert {r["name"] for r in m["requirements"]} == {"Python", "Cloud"}
    assert client.post("/api/analytics/skills/roles/999/matches").status_code == 405
    # The manager sees only their direct reports; the employee and the executive see no names.
    as_person(org.lead)
    mine = client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").json()
    assert mine["scope_label"] == "Your direct reports" and mine["total"] == 6
    assert client.get("/api/analytics/skills/roles").status_code == 403  # the bench is for HR and executives
    as_person(org.executive)
    assert client.get("/api/analytics/skills/roles").status_code == 200
    assert client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").status_code == 403
    as_person(org.devs[0])
    assert client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").status_code == 403
    assert client.get("/api/analytics/skills").status_code == 403


# ---------- FR-ANL-24: a person's opportunities ----------

def test_fr_anl_24_person_shows_fit_strengths_roles_and_trainings(client, org, skills, as_person):
    as_person(org.hr)
    deniz = dev(org, "Deniz")
    p = client.get(f"/api/analytics/skills/people/{deniz.employee_id}").json()
    assert p["current"]["readiness"] == 42 and p["current"]["band"] == "develop"
    assert {g["name"] for g in p["current"]["gaps"]} == {"Python", "SQL"}
    assert p["trainings"][0]["title"] == "Python boost" and p["trainings"][0]["closes"] == ["Python 1 → 3"]
    assert p["trainings"][0]["for_role"] == "Current role"
    ece = client.get(f"/api/analytics/skills/people/{dev(org, 'Ece').employee_id}").json()
    assert ece["strengths"][0] == {"competency_id": skills["ids"]["Python"], "name": "Python", "level": 5, "required": 3}
    assert ece["roles"][0]["position_id"] == skills["lead_position"] and ece["roles"][0]["readiness"] == 100
    assert "Python" in ece["mentor_for"]  # an expert in a short competency
    as_person(org.lead)
    assert client.get(f"/api/analytics/skills/people/{deniz.employee_id}").status_code == 200
    as_person(deniz)
    assert client.get(f"/api/analytics/skills/people/{deniz.employee_id}").status_code == 403
    as_person(org.devs[0])
    assert client.get(f"/api/analytics/skills/people/{deniz.employee_id}").status_code == 403


# ---------- FR-ANL-25: strategic skill targets ----------

def test_fr_anl_25_skill_targets_with_progress_and_access(client, org, skills, as_person, db):
    as_person(org.executive)
    due = str(date.today() + timedelta(days=120))
    body = {"competency_id": skills["ids"]["Cloud"], "level": 3, "people_needed": 3, "due_date": due,
            "note": "The new platform"}
    created = client.post("/api/analytics/skills/targets", json=body)
    assert created.status_code == 201, created.text
    t = created.json()
    assert (t["have"], t["in_training"], t["remaining"], t["status"], t["department_name"]) == \
        (2, 0, 1, "behind", "Whole company")
    assert client.post("/api/analytics/skills/targets", json=body).status_code == 409
    assert client.post("/api/analytics/skills/targets",
                       json={**body, "level": 4, "due_date": str(date.today())}).status_code == 422
    # A training that reaches the level counts toward the target.
    as_person(org.hr)
    cloud = client.post("/api/trainings", json={"title": "Cloud basics", "competencies": [
        {"competency_id": skills["ids"]["Cloud"], "level_gained": 3}]}).json()
    bora = dev(org, "Bora")
    as_person(bora)
    enrollment = client.post(f"/api/trainings/{cloud['id']}/enroll", json={}).json()
    as_person(org.lead)
    client.post(f"/api/enrollments/{enrollment['id']}/approve", json={})
    targets = client.get("/api/analytics/skills/targets").json()
    assert (targets[0]["in_training"], targets[0]["status"], targets[0]["can_edit"]) == (1, "on_track", False)
    assert client.post("/api/analytics/skills/targets", json={**body, "level": 2}).status_code == 403
    as_person(org.hr)
    d = overview(client)
    assert d["targets"][0]["id"] == t["id"] and next(k for k in d["kpis"] if k["key"] == "targets")["value"] == 1
    updated = client.put(f"/api/analytics/skills/targets/{t['id']}",
                         json={**body, "people_needed": 2, "department_id": org.engineering}).json()
    assert (updated["status"], updated["department_name"]) == ("met", "Engineering")
    assert client.delete(f"/api/analytics/skills/targets/{t['id']}").status_code == 204
    actions = {a.action for a in db.query(AuditLog).filter(AuditLog.action.like("skill_target.%"))}
    assert actions == {"skill_target.created", "skill_target.updated", "skill_target.deleted"}


# ---------- FR-ANL-26: suggesting a role ----------

def test_fr_anl_26_role_suggestion_is_recorded_and_notifies_employee_and_manager(client, org, skills, as_person, db):
    as_person(org.hr)
    ece = dev(org, "Ece")
    body = {"employee_id": ece.employee_id, "position_id": skills["lead_position"], "note": "Lead the new team"}
    r = client.post("/api/analytics/skills/suggestions", json=body)
    assert r.status_code == 201, r.text
    assert (r.json()["readiness"], r.json()["position_title"]) == (100, "Engineering Lead")
    assert client.post("/api/analytics/skills/suggestions", json=body).status_code == 409  # within 90 days
    assert client.post("/api/analytics/skills/suggestions",
                       json={**body, "position_id": org.dev_position}).status_code == 409  # her own position
    titles = {(n.user_id, n.title) for n in db.query(Notification)}
    ece_user = client.get(f"/api/employees/{ece.employee_id}").json()["user_id"]
    lena_user = client.get(f"/api/employees/{org.lead.employee_id}").json()["user_id"]
    assert (ece_user, "A role that fits your skills") in titles
    assert (lena_user, "Role suggested to your team member") in titles
    m = client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").json()
    assert m["items"][0]["suggested_on"] == str(date.today())
    assert db.query(AuditLog).filter_by(action="role.suggested").count() == 1
    # The manager suggests for direct reports only; colleagues cannot.
    as_person(org.lead)
    assert client.post("/api/analytics/skills/suggestions",
                       json={**body, "employee_id": dev(org, "Ada").employee_id}).status_code == 201
    assert len(client.get("/api/analytics/skills/suggestions").json()) == 2
    as_person(org.devs[1])
    assert client.post("/api/analytics/skills/suggestions",
                       json={**body, "employee_id": dev(org, "Cem").employee_id}).status_code == 403


# ---------- NFR-PRV-10: names only for HR and direct managers ----------

def test_nfr_prv_10_executives_see_aggregates_and_views_are_audited(client, org, skills, as_person, db):
    python = skills["ids"]["Python"]
    as_person(org.executive)
    d = overview(client)
    assert d["scope"]["can_see_people"] is False and d["scope"]["can_manage_targets"] is True
    detail = client.get(f"/api/analytics/skills/competencies/{python}").json()
    assert detail["names_visible"] is False and detail["experts"] == [] and detail["furthest_below"] == []
    assert detail["row"]["experts"] == 3  # the aggregate stays
    csv = client.get("/api/analytics/skills.csv")
    assert csv.status_code == 200 and "Python" in csv.text and "Ece" not in csv.text and "Deniz" not in csv.text
    as_person(org.lead)
    mine = overview(client)
    assert mine["scope"]["manager_scope"] and mine["scope"]["label"] == "Your organization"
    assert client.get("/api/analytics/skills.csv").status_code == 403
    lead_detail = client.get(f"/api/analytics/skills/competencies/{python}").json()
    assert {p["full_name"].split()[0] for p in lead_detail["experts"]} == {"Ada", "Ece"}  # not herself
    as_person(org.hr)
    client.get(f"/api/analytics/skills/people/{dev(org, 'Cem').employee_id}")
    client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches")
    actions = {a.action for a in db.query(AuditLog)}
    assert {"analytics.skills_exported", "skills.competency_viewed", "skills.person_viewed",
            "skills.matches_viewed"} <= actions
    match = client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").json()["items"][0]
    assert match["risk"] is None  # no attrition model yet; with one, only HR sees the level


# ---------- NFR-MOD-06: configurable thresholds ----------

def test_nfr_mod_06_thresholds_are_configurable(client, org, skills, as_person, settings):
    as_person(org.hr)
    before = overview(client)
    assert "shortage" in row(before, "Python")["flags"]
    settings.analytics.skills.shortage_coverage = 70
    settings.analytics.skills.ready_now = 50
    settings.analytics.skills.ready_soon = 40
    settings.analytics.skills.min_experts = 1
    settings.analytics.skills.max_matches = 5
    after = overview(client)
    assert "shortage" not in row(after, "Python")["flags"] and "thin_bench" not in row(after, "Cloud")["flags"]
    m = client.get(f"/api/analytics/skills/roles/{skills['lead_position']}/matches").json()
    assert len(m["items"]) == 5 and m["items"][1]["band"] == "ready_now"  # Ada at 50 %
