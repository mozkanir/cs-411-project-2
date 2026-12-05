"""Attendance and work arrangements (FR-CORE-07, FR-CORE-09)."""

from datetime import date, datetime, timedelta, timezone

from app.core_hr.attendance import service as attendance

YESTERDAY = date.today() - timedelta(days=1)


def at(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc).isoformat()


def test_fr_core_07_check_in_and_out(client, team, login):
    login(team.dev.email, team.dev.password)
    assert client.get("/api/attendance/today").json()["checked_in"] is False

    status = client.post("/api/attendance/check-in").json()
    assert status["checked_in"] and not status["checked_out"]
    assert client.post("/api/attendance/check-in").status_code == 409

    status = client.post("/api/attendance/check-out").json()
    assert status["checked_out"] and status["day"]["worked_hours"] is not None
    assert client.post("/api/attendance/check-out").status_code == 409


def test_fr_core_07_check_out_needs_check_in(client, team, login):
    login(team.dev.email, team.dev.password)
    assert client.post("/api/attendance/check-out").status_code == 409


def test_fr_core_07_worked_hours_and_overtime(client, team, login):
    url = f"/api/attendance/employees/{team.dev.id}/{YESTERDAY}"
    response = client.put(url, json={"check_in": at(YESTERDAY, 8), "check_out": at(YESTERDAY, 18, 30),
                                     "note": "Forgot to check out"})
    assert response.status_code == 200
    day = response.json()
    assert (day["worked_hours"], day["overtime_hours"], day["corrected"]) == (10.5, 2.5, True)

    report = client.get(f"/api/attendance/employees/{team.dev.id}",
                        params={"year": YESTERDAY.year, "month": YESTERDAY.month}).json()
    assert (report["days_present"], report["worked_hours"], report["overtime_hours"]) == (1, 10.5, 2.5)


def test_fr_core_07_overtime_is_available_to_payroll(client, team, db, settings):
    client.put(f"/api/attendance/employees/{team.dev.id}/{YESTERDAY}",
               json={"check_in": at(YESTERDAY, 9), "check_out": at(YESTERDAY, 20), "note": "Release day"})
    assert attendance.overtime_hours(db, settings, team.dev.id, YESTERDAY.year, YESTERDAY.month) == 3.0


def test_nfr_mod_01_standard_working_day_comes_from_config(client, team, settings):
    settings.working_time.standard_hours_per_day = 7.5
    day = client.put(f"/api/attendance/employees/{team.dev.id}/{YESTERDAY}",
                     json={"check_in": at(YESTERDAY, 9), "check_out": at(YESTERDAY, 18), "note": "Fix"}).json()
    assert day["overtime_hours"] == 1.5


def test_fr_core_07_corrections_are_for_hr_and_audited(client, team, login, make_user):
    body = {"check_in": at(YESTERDAY, 9), "check_out": at(YESTERDAY, 17), "note": "Fix"}
    client.put(f"/api/attendance/employees/{team.dev.id}/{YESTERDAY}", json=body)
    make_user("root@hrm.local", "admin")
    login("root@hrm.local")
    assert client.get("/api/audit", params={"action": "attendance.corrected"}).json()["total"] == 1

    login(team.lead.email, team.lead.password)
    assert client.put(f"/api/attendance/employees/{team.dev.id}/{YESTERDAY}", json=body).status_code == 403


def test_fr_core_07_attendance_privacy(client, team, login):
    login(team.lead.email, team.lead.password)
    assert client.get(f"/api/attendance/employees/{team.dev.id}").status_code == 200  # direct report
    assert client.get(f"/api/attendance/employees/{team.other.id}").status_code == 403

    login(team.dev.email, team.dev.password)
    assert client.get(f"/api/attendance/employees/{team.dev.id}").status_code == 200
    assert client.get(f"/api/attendance/employees/{team.lead.id}").status_code == 403


def test_fr_core_09_work_arrangement(client, team, login):
    url = f"/api/work-arrangements/{team.dev.id}"
    assert client.get(url).json()["arrangement"] == "on_site"
    assert client.put(url, json={"arrangement": "hybrid"}).json()["arrangement"] == "hybrid"
    assert client.put(url, json={"arrangement": "moon"}).status_code == 422

    login(team.dev.email, team.dev.password)
    assert client.get("/api/attendance/today").json()["arrangement"] == "hybrid"
    assert client.put(url, json={"arrangement": "remote"}).status_code == 403
