"""Learning & development (FR-TAL-14, FR-TAL-15)."""

import pytest


@pytest.fixture
def python_course(client, company, as_person):
    as_person(company.hr)
    response = client.post("/api/trainings", json={
        "title": "Advanced Python", "provider": "PyAcademy", "capacity": 1, "duration_hours": 16,
        "certificate_name": "Certified Python Developer",
        "competencies": [{"competency_id": company.python, "level_gained": 4}]})
    assert response.status_code == 201, response.text
    return response.json()


def test_fr_tal_14_hr_manages_training_programs(client, company, python_course, as_person):
    assert python_course["competencies"] == [{"competency_id": company.python, "competency_name": "Python",
                                              "level_gained": 4}]
    as_person(company.hr)
    bad = client.post("/api/trainings", json={"title": "Bad", "competencies": [{"competency_id": 999, "level_gained": 3}]})
    assert bad.status_code == 404
    as_person(company.dev)
    assert [p["title"] for p in client.get("/api/trainings").json()] == ["Advanced Python"]
    assert client.post("/api/trainings", json={"title": "Mine"}).status_code == 403


def test_fr_tal_14_enroll_approve_complete(client, company, python_course, as_person, db):
    as_person(company.dev)
    enrollment = client.post(f"/api/trainings/{python_course['id']}/enroll", json={"note": "For the API project"})
    assert enrollment.status_code == 201 and enrollment.json()["status"] == "requested"
    assert client.post(f"/api/trainings/{python_course['id']}/enroll", json={}).status_code == 409
    assert client.get("/api/trainings").json()[0]["my_status"] == "requested"
    assert client.post(f"/api/enrollments/{enrollment.json()['id']}/approve", json={}).status_code == 403  # own

    as_person(company.other)  # not Deniz's manager
    assert client.post(f"/api/enrollments/{enrollment.json()['id']}/approve", json={}).status_code == 403

    as_person(company.lead)  # the manager approves
    assert any(n["title"] == "Training request to approve" for n in client.get("/api/notifications").json()["items"])
    pending = client.get("/api/enrollments", params={"scope": "approvals"}).json()
    assert [e["employee_name"] for e in pending] == ["Deniz Test"] and pending[0]["can_decide"]
    assert client.post(f"/api/enrollments/{pending[0]['id']}/approve", json={}).json()["status"] == "approved"

    as_person(company.hr)  # HR marks it completed
    done = client.post(f"/api/enrollments/{pending[0]['id']}/complete")
    assert done.status_code == 200 and done.json()["status"] == "completed"
    qualifications = client.get(f"/api/employees/{company.dev.employee_id}/qualifications").json()
    assert [(q["kind"], q["title"], q["institution"]) for q in qualifications] == \
        [("certificate", "Certified Python Developer", "PyAcademy")]
    levels = client.get(f"/api/competencies/employees/{company.dev.employee_id}").json()
    assert [(l["competency_name"], l["level"], l["assessed_by_name"]) for l in levels] == \
        [("Python", 4, "Training completed")]
    assert client.post(f"/api/enrollments/{pending[0]['id']}/complete").status_code == 409


def test_fr_tal_14_capacity_and_rejection(client, company, python_course, as_person):
    as_person(company.dev)
    first = client.post(f"/api/trainings/{python_course['id']}/enroll", json={}).json()
    as_person(company.other)  # Omer has no manager: HR decides
    second = client.post(f"/api/trainings/{python_course['id']}/enroll", json={}).json()
    as_person(company.hr)
    assert client.post(f"/api/enrollments/{first['id']}/approve", json={}).status_code == 200
    assert client.post(f"/api/enrollments/{second['id']}/approve", json={}).status_code == 409  # full (capacity 1)
    assert client.post(f"/api/enrollments/{second['id']}/reject", json={"note": "Next quarter"}).json()["status"] == "rejected"
    as_person(company.other)
    assert client.get("/api/enrollments").json()[0]["status"] == "rejected"


def test_fr_tal_15_skill_gaps_and_recommendations(client, company, python_course, as_person):
    as_person(company.hr)
    client.post("/api/trainings", json={"title": "SQL basics", "competencies": [{"competency_id": company.sql, "level_gained": 2}]})
    client.post("/api/trainings", json={"title": "Public speaking",
                                        "competencies": [{"competency_id": company.communication, "level_gained": 4}]})
    as_person(company.lead)
    client.put(f"/api/competencies/employees/{company.dev.employee_id}",
               json={"items": [{"competency_id": company.python, "level": 2}, {"competency_id": company.sql, "level": 1}]})

    as_person(company.dev)  # Backend Developer needs Python 4, SQL 2
    report = client.get("/api/learning/gaps").json()
    assert report["is_current_position"] and report["position_title"] == "Backend Developer"
    assert [(g["competency_name"], g["gap"]) for g in report["gaps"]] == [("Python", 2), ("SQL", 1)]
    assert report["readiness"] == 50  # (2/4 + 1/2) / 2
    ranked = [(r["program"]["title"], r["score"], r["closes"]) for r in report["recommendations"]]
    assert ranked == [("Advanced Python", 2, ["Python 2 → 4"]), ("SQL basics", 1, ["SQL 1 → 2"])]  # no public speaking

    target = client.get("/api/learning/gaps", params={"position_id": company.lead_position}).json()
    assert not target["is_current_position"] and target["gaps"] == []  # the lead position has no requirements

    as_person(company.other)
    assert client.get("/api/learning/gaps", params={"employee_id": company.dev.employee_id}).status_code == 403
