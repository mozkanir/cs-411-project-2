"""Employee and manager self-service (FR-CORE-13, FR-CORE-14, FR-CORE-15)."""

from datetime import date, timedelta

from sqlalchemy import select, text

from app.core_hr.leave.models import LeaveRequest, LeaveType


# ---------- FR-CORE-13: personal fields ----------

def test_fr_core_13_employee_updates_phone_address_and_iban(client, team, login, db):
    login(team.dev.email, team.dev.password)
    response = client.patch("/api/employees/me", json={"phone": "+90 555 111 2233", "address": "Ankara",
                                                       "iban": "tr33 0006 1005 1978 6457 8413 26"})
    assert response.status_code == 200, response.text
    me = response.json()
    assert (me["phone"], me["address"]) == ("+90 555 111 2233", "Ankara")
    assert me["iban_masked"].endswith("1326") and "TR33" not in me["iban_masked"]
    assert client.get(f"/api/employees/{team.dev.id}/sensitive").json()["iban"] == "TR330006100519786457841326"
    stored = db.execute(text("SELECT iban FROM employees WHERE id = :id"), {"id": team.dev.id}).scalar_one()
    assert "TR33" not in stored  # still encrypted at rest


def test_fr_core_13_other_fields_are_not_self_service(client, team, login):
    login(team.dev.email, team.dev.password)
    me = client.patch("/api/employees/me", json={"first_name": "Hacker", "manager_id": None,
                                                 "phone": "+90 555 000 0000"}).json()
    assert me["first_name"] == "Deniz" and me["manager_id"] == team.lead.id
    assert client.patch("/api/employees/me", json={"iban": "not-an-iban"}).status_code == 422
    assert client.patch(f"/api/employees/{team.dev.id}", json={"phone": "+90 555 000 0001"}).status_code == 403


def test_fr_core_13_self_update_is_audited_without_values(client, team, login, as_admin):
    login(team.dev.email, team.dev.password)
    client.patch("/api/employees/me", json={"iban": "TR330006100519786457841326"})
    login("admin@hrm.local", "admin12345")
    entries = client.get("/api/audit", params={"action": "employee.sensitive_updated"}).json()["items"]
    assert entries and all("TR33" not in (e["details"] or "") for e in entries)


# ---------- FR-CORE-14: HR requests ----------

def submit(client, subject="Employment certificate for visa", category="employment_certificate"):
    return client.post("/api/hr-requests", json={"category": category, "subject": subject,
                                                 "details": "Needed by Friday"})


def test_fr_core_14_employee_submits_and_hr_completes(client, team, login):
    login(team.dev.email, team.dev.password)
    created = submit(client)
    assert created.status_code == 201 and created.json()["status"] == "open"
    request_id = created.json()["id"]

    login(team.hr.email, team.hr.password)
    assert any(n["link"] == "/requests.html#inbox" for n in client.get("/api/notifications").json()["items"])
    active = client.get("/api/hr-requests", params={"status": "active"}).json()
    assert [r["id"] for r in active["items"]] == [request_id] and active["items"][0]["can_handle"]

    assert client.post(f"/api/hr-requests/{request_id}/start").json()["status"] == "in_progress"
    done = client.post(f"/api/hr-requests/{request_id}/complete",
                       json={"response": "Uploaded to your documents"}).json()
    assert done["status"] == "completed" and done["handled_by_name"]
    assert client.post(f"/api/hr-requests/{request_id}/reject", json={"response": "x"}).status_code == 409

    login(team.dev.email, team.dev.password)
    mine = client.get("/api/hr-requests").json()["items"][0]
    assert mine["status"] == "completed" and mine["response"] == "Uploaded to your documents"
    notes = client.get("/api/notifications").json()["items"]
    assert notes[0]["title"] == "Your HR request is completed"


def test_fr_core_14_rejection_needs_a_reason(client, team, login):
    login(team.dev.email, team.dev.password)
    request_id = submit(client).json()["id"]
    login(team.hr.email, team.hr.password)
    assert client.post(f"/api/hr-requests/{request_id}/reject", json={}).status_code == 422
    assert client.post(f"/api/hr-requests/{request_id}/reject",
                       json={"response": "Please ask payroll"}).json()["status"] == "rejected"


def test_fr_core_14_employees_see_only_their_own_requests(client, team, login):
    login(team.dev.email, team.dev.password)
    request_id = submit(client).json()["id"]
    login(team.lead.email, team.lead.password)  # even the manager cannot see it
    assert client.get("/api/hr-requests").json()["total"] == 0
    assert client.get(f"/api/hr-requests/{request_id}").status_code == 403
    assert client.post(f"/api/hr-requests/{request_id}/start").status_code == 403


def test_fr_core_14_cancel_only_before_hr_starts(client, team, login):
    login(team.dev.email, team.dev.password)
    first, second = submit(client).json()["id"], submit(client, "Update my diploma").json()["id"]
    assert client.post(f"/api/hr-requests/{first}/cancel").json()["status"] == "cancelled"

    login(team.hr.email, team.hr.password)
    client.post(f"/api/hr-requests/{second}/start")
    login(team.dev.email, team.dev.password)
    assert client.post(f"/api/hr-requests/{second}/cancel").status_code == 409


def test_fr_core_14_hr_cannot_handle_own_request(client, team, login):
    login(team.hr.email, team.hr.password)
    request_id = submit(client).json()["id"]
    assert client.post(f"/api/hr-requests/{request_id}/start").status_code == 403
    assert client.get("/api/hr-requests", params={"mine": True}).json()["items"][0]["can_handle"] is False


# ---------- FR-CORE-15: my team ----------

def test_fr_core_15_manager_sees_team_with_attendance_and_pending_leave(client, team, login, db):
    login(team.dev.email, team.dev.password)
    client.post("/api/attendance/check-in")
    start = date.today() + timedelta(days=30)
    start += timedelta(days=(7 - start.weekday()) % 7)  # a Monday
    types = {t["code"]: t["id"] for t in client.get("/api/leave/types").json()}
    client.post("/api/leave/requests", json={"leave_type_id": types["ANNUAL"], "start_date": str(start),
                                             "end_date": str(start + timedelta(days=1))})

    login(team.lead.email, team.lead.password)
    data = client.get("/api/team").json()
    assert [m["employee"]["id"] for m in data["members"]] == [team.dev.id]  # only direct reports
    dev = data["members"][0]
    assert dev["today"]["check_in"] and dev["pending_leave_requests"] == 1 and dev["on_leave"] is None
    assert (data["present"], data["pending_leave_requests"]) == (1, 1)


def test_fr_core_15_team_shows_who_is_on_leave_today(client, team, login, db):
    sick = db.scalar(select(LeaveType).where(LeaveType.code == "SICK"))
    db.add(LeaveRequest(employee_id=team.dev.id, leave_type_id=sick.id, start_date=date.today(),
                        end_date=date.today(), days=1, status="approved"))
    db.commit()
    login(team.lead.email, team.lead.password)
    data = client.get("/api/team").json()
    assert data["members"][0]["on_leave"] == sick.name and data["on_leave"] == 1


def test_fr_core_15_people_without_reports_have_an_empty_team(client, team, login):
    login(team.dev.email, team.dev.password)
    assert client.get("/api/team").json()["members"] == []


def test_fr_core_14_attendance_correction_request(client, team, login):
    login(team.dev.email, team.dev.password)
    created = submit(client, "Attendance correction for 4 Dec", "attendance_correction").json()
    assert created["category"] == "attendance_correction"
    login(team.hr.email, team.hr.password)
    assert client.get("/api/hr-requests", params={"status": "open"}).json()["items"][0]["can_handle"]
