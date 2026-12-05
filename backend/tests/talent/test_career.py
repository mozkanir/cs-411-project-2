"""Career & succession planning (FR-TAL-16 career paths, FR-TAL-17, FR-TAL-18)."""

from datetime import date, timedelta

import pytest


@pytest.fixture
def path(client, company, as_person):
    as_person(company.hr)
    response = client.post("/api/career-paths", json={
        "name": "Engineering ladder", "position_ids": [company.dev_position, company.lead_position]})
    assert response.status_code == 201, response.text
    return response.json()


def test_fr_tal_16_hr_defines_career_paths(client, company, path, as_person):
    assert [s["position_title"] for s in path["steps"]] == ["Backend Developer", "Engineering Lead"]
    as_person(company.hr)
    assert client.post("/api/career-paths", json={"name": "engineering LADDER",
                                                  "position_ids": [company.dev_position, company.lead_position]}).status_code == 409
    assert client.post("/api/career-paths", json={"name": "Loop", "position_ids": [company.dev_position,
                                                                                    company.dev_position]}).status_code == 422
    as_person(company.dev)
    assert client.post("/api/career-paths", json={"name": "Mine", "position_ids": [1, 2]}).status_code == 403


def test_fr_tal_16_employee_sees_next_steps_with_gaps_and_open_jobs(client, company, path, as_person,
                                                                    open_posting):
    as_person(company.hr)
    client.put(f"/api/competencies/positions/{company.lead_position}",
               json={"items": [{"competency_id": company.communication, "level": 4}]})
    posting_id = open_posting(position_id=company.lead_position, visibility="internal")
    as_person(company.lead)
    client.put(f"/api/competencies/employees/{company.dev.employee_id}",
               json={"items": [{"competency_id": company.communication, "level": 3}]})

    as_person(company.dev)
    view = client.get("/api/career/me").json()
    assert view["position_title"] == "Backend Developer" and [p["name"] for p in view["paths"]] == ["Engineering ladder"]
    step = view["next_steps"][0]
    assert (step["position_title"], step["readiness"], step["open_posting_id"]) == ("Engineering Lead", 75, posting_id)
    assert [(g["competency_name"], g["required"], g["current"]) for g in step["gaps"]] == [("Communication", 4, 3)]

    as_person(company.lead)  # the manager can look at a report's career view; a colleague cannot
    assert client.get("/api/career/me", params={"employee_id": company.dev.employee_id}).status_code == 200
    as_person(company.other)
    assert client.get("/api/career/me", params={"employee_id": company.dev.employee_id}).status_code == 403


def complete_review(client, company, as_person, rating):
    as_person(company.hr)
    cycle = client.post("/api/review-cycles", json={"name": "Spring review", "start_date": str(date.today() - timedelta(days=30)),
                                                    "end_date": str(date.today() + timedelta(days=30))}).json()
    as_person(company.lead)
    review = client.get("/api/reviews", params={"cycle_id": cycle["id"], "scope": "team"}).json()[0]
    client.post(f"/api/reviews/{review['id']}/manager", json={"rating": rating})


def test_fr_tal_17_potential_and_nine_box(client, company, as_person):
    complete_review(client, company, as_person, rating=5)
    as_person(company.lead)
    entry = client.post(f"/api/talent-review/{company.dev.employee_id}/potential", json={"potential": "high"})
    assert entry.status_code == 200, entry.text
    assert (entry.json()["box"], entry.json()["box_label"], entry.json()["high_potential"]) == (9, "Star", True)
    team = client.get("/api/talent-review").json()
    assert [e["full_name"] for e in team] == ["Deniz Test"]  # managers see their direct reports
    assert client.post(f"/api/talent-review/{company.other.employee_id}/potential",
                       json={"potential": "low"}).status_code == 403

    client.post(f"/api/talent-review/{company.dev.employee_id}/potential", json={"potential": "medium"})
    assert client.get("/api/talent-review").json()[0]["box_label"] == "High performer"  # the latest rating counts

    as_person(company.hr)  # HR sees everyone; people without both ratings are not placed
    everyone = {e["full_name"]: e for e in client.get("/api/talent-review").json()}
    assert set(everyone) == {"Lena Test", "Deniz Test", "Omer Test"} and everyone["Omer Test"]["box"] is None
    as_person(company.dev)
    assert client.get("/api/talent-review").status_code == 403


def test_fr_tal_17_high_potential_needs_the_configured_rating(settings, client, company, as_person):
    settings.talent.high_potential_min_rating = 5
    complete_review(client, company, as_person, rating=4)
    as_person(company.lead)
    entry = client.post(f"/api/talent-review/{company.dev.employee_id}/potential", json={"potential": "high"}).json()
    assert entry["box_label"] == "Star" and not entry["high_potential"]


def test_fr_tal_18_critical_positions_and_successors(client, company, as_person, make_user, login):
    as_person(company.hr)
    critical = client.post("/api/succession", json={"position_id": company.lead_position, "reason": "Only one lead"})
    assert critical.status_code == 201 and critical.json()["at_risk"] and critical.json()["incumbents"] == 1
    assert client.post("/api/succession", json={"position_id": company.lead_position}).status_code == 409
    cp = critical.json()["id"]

    later = client.post(f"/api/succession/{cp}/successors",
                        json={"employee_id": company.other.employee_id, "readiness": "three_plus_years"})
    assert later.json()["at_risk"]
    ready = client.post(f"/api/succession/{cp}/successors",
                        json={"employee_id": company.dev.employee_id, "readiness": "ready_now"}).json()
    assert not ready["at_risk"] and ready["ready_now"] == 1
    assert [s["full_name"] for s in ready["successors"]] == ["Deniz Test", "Omer Test"]  # ready first
    assert client.post(f"/api/succession/{cp}/successors",  # Lena already holds the position
                       json={"employee_id": company.lead.employee_id, "readiness": "ready_now"}).status_code == 409

    make_user("ceo@hrm.local", "executive")
    login("ceo@hrm.local")  # executives can read the plan but not change it
    assert client.get("/api/succession").json()[0]["position_title"] == "Engineering Lead"
    assert client.post("/api/succession", json={"position_id": company.dev_position}).status_code == 403
    as_person(company.lead)
    assert client.get("/api/succession").status_code == 403

    as_person(company.hr)
    successor_id = ready["successors"][0]["id"]
    assert client.delete(f"/api/successors/{successor_id}").json()["at_risk"]
