"""Competency catalog (FR-TAL-13)."""


def test_fr_tal_13_hr_maintains_the_catalog(client, company, as_person):
    as_person(company.hr)
    created = client.post("/api/competencies", json={"name": "Docker", "category": "Technical"})
    assert created.status_code == 201
    assert client.post("/api/competencies", json={"name": "docker", "category": "Technical"}).status_code == 409
    renamed = client.patch(f"/api/competencies/{created.json()['id']}", json={"name": "Docker & Kubernetes"})
    assert renamed.json()["name"] == "Docker & Kubernetes"
    assert client.delete(f"/api/competencies/{created.json()['id']}").status_code == 204
    # A competency required by a position cannot be deleted.
    assert client.delete(f"/api/competencies/{company.python}").status_code == 409

    as_person(company.dev)
    assert {c["name"] for c in client.get("/api/competencies").json()} == {"Python", "SQL", "Communication"}
    assert client.post("/api/competencies", json={"name": "Go", "category": "Technical"}).status_code == 403


def test_fr_tal_13_hr_sets_required_levels_per_position(client, company, as_person):
    as_person(company.dev)
    required = client.get(f"/api/competencies/positions/{company.dev_position}").json()
    assert {(r["competency_name"], r["level"]) for r in required} == {("Python", 4), ("SQL", 2)}
    assert client.put(f"/api/competencies/positions/{company.dev_position}", json={"items": []}).status_code == 403

    as_person(company.hr)
    bad = client.put(f"/api/competencies/positions/{company.dev_position}",
                     json={"items": [{"competency_id": company.python, "level": 6}]})
    assert bad.status_code == 422
    replaced = client.put(f"/api/competencies/positions/{company.dev_position}",
                          json={"items": [{"competency_id": company.communication, "level": 3}]})
    assert [r["competency_name"] for r in replaced.json()] == ["Communication"]


def test_fr_tal_13_manager_assesses_direct_reports_only(client, company, as_person):
    as_person(company.lead)
    response = client.put(f"/api/competencies/employees/{company.dev.employee_id}",
                          json={"items": [{"competency_id": company.python, "level": 3}]})
    assert response.status_code == 200, response.text
    assert response.json()[0]["level_name"] == "Competent" and response.json()[0]["assessed_by_name"]
    # Omer does not report to Lena.
    assert client.put(f"/api/competencies/employees/{company.other.employee_id}",
                      json={"items": [{"competency_id": company.python, "level": 3}]}).status_code == 403

    as_person(company.dev)  # sees own levels but cannot assess themselves
    assert client.get(f"/api/competencies/employees/{company.dev.employee_id}").json()[0]["level"] == 3
    assert client.put(f"/api/competencies/employees/{company.dev.employee_id}",
                      json={"items": [{"competency_id": company.python, "level": 5}]}).status_code == 403

    as_person(company.other)  # a colleague cannot see someone else's levels
    assert client.get(f"/api/competencies/employees/{company.dev.employee_id}").status_code == 403
