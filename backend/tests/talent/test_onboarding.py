"""Onboarding & offboarding (FR-TAL-07, FR-TAL-08)."""

from datetime import date, timedelta

from sqlalchemy import text

from tests.talent.test_recruitment import advance, applied

TASK = {"title": "Install the sales CRM", "responsible": "it", "due_offset_days": 0}


def hire(client, company, first="Nora", days_ago=0, position=None):
    response = client.post("/api/employees", json={
        "first_name": first, "last_name": "New", "email": f"{first.lower()}@company.com",
        "position_id": position or company.dev_position, "manager_id": company.lead.employee_id,
        "hire_date": str(date.today() - timedelta(days=days_ago))})
    assert response.status_code == 201, response.text
    return response.json()


def checklist_of(client, employee_id, kind="onboarding"):
    items = client.get("/api/checklists", params={"kind": kind, "size": 100}).json()["items"]
    found = [c for c in items if c["employee_id"] == employee_id]
    return client.get(f"/api/checklists/{found[0]['id']}").json() if found else None


def test_fr_tal_07_default_templates_and_hr_templates(client, company, as_person):
    as_person(company.hr)
    templates = client.get("/api/checklist-templates").json()
    assert {t["kind"] for t in templates} == {"onboarding", "offboarding"}
    assert {t["responsible"] for t in templates[0]["tasks"]} >= {"hr", "it", "manager"}

    body = {"kind": "onboarding", "name": "Engineering onboarding", "department_id": company.department_id,
            "tasks": [TASK, {"title": "Pair with a senior developer", "responsible": "manager", "due_offset_days": 2}]}
    created = client.post("/api/checklist-templates", json=body)
    assert created.status_code == 201 and created.json()["department_name"] == "Engineering"
    assert client.post("/api/checklist-templates", json=body).status_code == 409  # one active per department
    assert client.post("/api/checklist-templates", json={**body, "tasks": []}).status_code == 422

    as_person(company.lead)
    assert client.get("/api/checklist-templates").status_code == 403


def test_fr_tal_08_hiring_starts_onboarding_automatically(client, company, as_person, login):
    as_person(company.hr)
    new = hire(client, company)
    employee_id = new["employee"]["id"]
    checklist = checklist_of(client, employee_id)
    assert checklist and checklist["template_name"] == "Standard onboarding" and checklist["progress"] == 0
    by_role = {}
    for task in checklist["tasks"]:
        by_role.setdefault(task["responsible"], set()).add(task["assignee_name"])
    assert by_role["employee"] == {"Nora New"} and by_role["manager"] == {"Lena"}
    assert by_role["hr"] == {None} and by_role["it"] == {None}  # pools
    first = min(t["due_date"] for t in checklist["tasks"])
    assert first == str(date.today() - timedelta(days=3))  # due dates relative to the hire date

    as_person(company.lead)
    assert any(n["title"] == "New onboarding task" for n in client.get("/api/notifications").json()["items"])
    # (The fixture's own hires have checklists too; look at Nora's.)
    lead_tasks = [t for t in client.get("/api/checklist-tasks/mine").json() if t["employee_name"] == "Nora New"]
    assert lead_tasks and {t["responsible"] for t in lead_tasks} == {"manager"}
    assert client.get(f"/api/checklists/{checklist['id']}").status_code == 200  # Nora reports to Lena

    login(new["employee"]["email"], new["temporary_password"])
    mine = client.get("/api/checklist-tasks/mine").json()
    assert {t["responsible"] for t in mine} == {"employee"}
    assert client.post(f"/api/checklist-tasks/{mine[0]['id']}/complete").json()["completed_by_name"] == "Nora New"
    assert client.post(f"/api/checklist-tasks/{lead_tasks[0]['id']}/complete").status_code == 403

    as_person(company.other)  # not involved
    assert client.get(f"/api/checklists/{checklist['id']}").status_code == 403

    as_person(company.hr)  # HR can complete everything; the checklist then completes
    for task in checklist_of(client, employee_id)["tasks"]:
        if not task["completed_at"]:
            assert client.post(f"/api/checklist-tasks/{task['id']}/complete").status_code == 200
    done = checklist_of(client, employee_id)
    assert done["progress"] == 100 and done["completed_at"]
    reopened = client.post(f"/api/checklist-tasks/{mine[0]['id']}/reopen")
    assert reopened.status_code == 200 and not checklist_of(client, employee_id)["completed_at"]


def test_fr_tal_08_department_template_and_it_pool(client, company, as_person, login):
    as_person(company.hr)
    client.post("/api/checklist-templates", json={"kind": "onboarding", "name": "Engineering onboarding",
                                                  "department_id": company.department_id, "tasks": [TASK]})
    new = hire(client, company)
    checklist = checklist_of(client, new["employee"]["id"])
    assert checklist["template_name"] == "Engineering onboarding" and len(checklist["tasks"]) == 1

    login("admin@hrm.local", "admin12345")  # IT administrators handle access tasks
    tasks = [t for t in client.get("/api/checklist-tasks/mine").json() if t["employee_name"] == "Nora New"]
    assert [t["title"] for t in tasks] == ["Install the sales CRM"] and tasks[0]["can_complete"]
    assert all(t["responsible"] == "it" for t in client.get("/api/checklist-tasks/mine").json())


def test_fr_tal_08_termination_starts_offboarding(client, company, as_person):
    as_person(company.hr)
    response = client.post(f"/api/employees/{company.dev.employee_id}/terminate",
                           json={"termination_date": str(date.today() + timedelta(days=10)), "reason": "Resignation"})
    assert response.status_code == 200, response.text
    checklist = checklist_of(client, company.dev.employee_id, "offboarding")
    assert checklist["template_name"] == "Standard offboarding"
    assert checklist["start_date"] == str(date.today() + timedelta(days=10))
    assert {t["assignee_name"] for t in checklist["tasks"] if t["responsible"] == "manager"} == {"Lena"}
    assert any("Revoke" in t["title"] and t["responsible"] == "it" for t in checklist["tasks"])


def test_fr_tal_08_hr_sees_progress_and_overdue_tasks(client, company, as_person):
    as_person(company.hr)
    hire(client, company, "Old", days_ago=30)  # every task is past its due date
    hire(client, company, "Fresh", days_ago=-20)
    summary = client.get("/api/checklists/summary").json()
    assert summary["open_onboarding"] == 5 and summary["overdue_tasks"] >= 12  # 3 fixture hires + 2
    rows = {c["employee_name"]: c for c in client.get("/api/checklists").json()["items"]}
    assert rows["Old New"]["overdue"] == rows["Old New"]["total"] and rows["Fresh New"]["overdue"] == 0
    # A second open onboarding for the same person is refused; HR can add one by hand otherwise.
    assert client.post("/api/checklists", json={"employee_id": rows["Old New"]["employee_id"],
                                                "kind": "onboarding"}).status_code == 409
    other = next(c for c in client.get("/api/checklists").json()["items"] if c["employee_name"] == "Omer Test")
    for task in client.get(f"/api/checklists/{other['id']}").json()["tasks"]:
        client.post(f"/api/checklist-tasks/{task['id']}/complete")
    manual = client.post("/api/checklists", json={"employee_id": company.other.employee_id, "kind": "onboarding"})
    assert manual.status_code == 201 and manual.json()["total"] == 12  # allowed once the first one is completed


def test_fr_tal_08_pipeline_hire_includes_onboarding(client, company, open_posting, candidate, as_person, db):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    advance(client, app_id, "offer")
    result = client.post(f"/api/applications/{app_id}/hire", json={"start_date": str(date.today())}).json()
    count = db.execute(text("SELECT count(*) FROM checklists WHERE employee_id = :e"),
                       {"e": result["employee_id"]}).scalar_one()
    assert count == 1
