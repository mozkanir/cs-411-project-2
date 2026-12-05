"""Leave types, balances and requests (FR-CORE-08, FR-CORE-09)."""

from datetime import date, timedelta

import pytest

from app.core_hr.leave import service as leave

# A fixed week in the middle of January next year, so tests never cross New Year.
_JAN_10 = date(date.today().year + 1, 1, 10)
MONDAY = _JAN_10 + timedelta(days=(7 - _JAN_10.weekday()) % 7)
FRIDAY = MONDAY + timedelta(days=4)


@pytest.fixture
def types(client, team):
    return {t["code"]: t["id"] for t in client.get("/api/leave/types").json()}


def request_leave(client, type_id, start, end, reason=None):
    return client.post("/api/leave/requests", json={"leave_type_id": type_id, "start_date": str(start),
                                                    "end_date": str(end), "reason": reason})


def balance(client, code, who="me"):
    return next(b for b in client.get(f"/api/leave/balances/{who}",
                                      params={"year": MONDAY.year}).json() if b["code"] == code)


# ---------- FR-CORE-09: leave types ----------

def test_fr_core_09_default_leave_types_come_from_config(client, types):
    assert set(types) == {"ANNUAL", "SICK", "UNPAID"}
    annual = next(t for t in client.get("/api/leave/types").json() if t["code"] == "ANNUAL")
    assert (annual["annual_days"], annual["paid"]) == (14, True)


def test_fr_core_09_hr_defines_leave_types(client, team, login):
    response = client.post("/api/leave/types", json={"code": "marriage", "name": "Marriage Leave", "annual_days": 3})
    assert response.status_code == 201 and response.json()["code"] == "MARRIAGE"
    assert client.patch(f"/api/leave/types/{response.json()['id']}", json={"annual_days": 5}).json()["annual_days"] == 5

    login(team.dev.email, team.dev.password)
    assert client.post("/api/leave/types", json={"code": "X", "name": "Xx", "annual_days": 1}).status_code == 403


# ---------- FR-CORE-08: requests and balances ----------

def test_fr_core_08_request_counts_working_days_and_reserves_balance(client, team, types, login):
    login(team.dev.email, team.dev.password)
    response = request_leave(client, types["ANNUAL"], MONDAY, MONDAY + timedelta(days=6))  # Mon–Sun
    assert response.status_code == 201
    assert (response.json()["days"], response.json()["status"]) == (5, "pending")

    b = balance(client, "ANNUAL")
    assert (b["entitlement"], b["used"], b["pending"], b["available"]) == (14, 0, 5, 9)


def test_fr_core_08_request_exceeding_balance_is_rejected(client, team, types, login):
    client.patch(f"/api/leave/types/{types['SICK']}", json={"annual_days": 3})
    login(team.dev.email, team.dev.password)
    assert request_leave(client, types["SICK"], MONDAY, MONDAY + timedelta(days=1)).status_code == 201  # 2 days
    response = request_leave(client, types["SICK"], FRIDAY - timedelta(days=1), FRIDAY)  # 2 more, 1 left
    assert response.status_code == 422
    assert "balance" in response.json()["detail"]


def test_fr_core_08_requests_cannot_overlap_or_fall_on_weekends(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_leave(client, types["ANNUAL"], MONDAY, FRIDAY)
    assert request_leave(client, types["SICK"], FRIDAY, FRIDAY).status_code == 409
    saturday = FRIDAY + timedelta(days=1)
    assert request_leave(client, types["ANNUAL"], saturday, saturday + timedelta(days=1)).status_code == 422


def test_fr_core_08_manager_approves_and_balance_is_updated(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["ANNUAL"], MONDAY, FRIDAY).json()["id"]

    login(team.lead.email, team.lead.password)
    titles = [n["title"] for n in client.get("/api/notifications").json()["items"]]
    assert "Leave request to review" in titles
    pending = client.get("/api/leave/requests", params={"status": "pending"}).json()["items"]
    assert [r["id"] for r in pending] == [request_id] and pending[0]["can_decide"]
    response = client.post(f"/api/leave/requests/{request_id}/approve", json={"note": "Enjoy"})
    assert response.status_code == 200 and response.json()["status"] == "approved"

    login(team.dev.email, team.dev.password)
    b = balance(client, "ANNUAL")
    assert (b["used"], b["pending"], b["available"]) == (5, 0, 9)
    titles = [n["title"] for n in client.get("/api/notifications").json()["items"]]
    assert "Your leave was approved" in titles


def test_fr_core_08_rejection_gives_the_days_back(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["ANNUAL"], MONDAY, FRIDAY).json()["id"]
    login(team.lead.email, team.lead.password)
    client.post(f"/api/leave/requests/{request_id}/reject", json={"note": "Release week"})

    login(team.dev.email, team.dev.password)
    assert balance(client, "ANNUAL")["available"] == 14


def test_fr_core_08_only_manager_or_hr_decides_and_never_on_own_request(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["ANNUAL"], MONDAY, FRIDAY).json()["id"]
    assert client.post(f"/api/leave/requests/{request_id}/approve", json={}).status_code == 403

    login(team.other.email, team.other.password)  # not the manager
    assert client.post(f"/api/leave/requests/{request_id}/approve", json={}).status_code == 403

    login(team.hr.email)  # HR can decide on behalf of the manager
    assert client.post(f"/api/leave/requests/{request_id}/approve", json={}).status_code == 200

    own = request_leave(client, types["ANNUAL"], MONDAY + timedelta(days=7), FRIDAY + timedelta(days=7)).json()
    assert client.post(f"/api/leave/requests/{own['id']}/approve", json={}).status_code == 403


def test_fr_core_08_decided_requests_cannot_be_decided_again(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["ANNUAL"], MONDAY, FRIDAY).json()["id"]
    login(team.lead.email, team.lead.password)
    client.post(f"/api/leave/requests/{request_id}/reject", json={})
    assert client.post(f"/api/leave/requests/{request_id}/approve", json={}).status_code == 409


def test_fr_core_08_employee_cancels_a_request(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["ANNUAL"], MONDAY, FRIDAY).json()["id"]
    assert client.post(f"/api/leave/requests/{request_id}/cancel").json()["status"] == "cancelled"
    assert balance(client, "ANNUAL")["available"] == 14


def test_fr_core_08_request_visibility(client, team, types, login):
    login(team.dev.email, team.dev.password)
    request_leave(client, types["ANNUAL"], MONDAY, FRIDAY)
    login(team.other.email, team.other.password)
    assert client.get("/api/leave/requests").json()["total"] == 0
    assert client.get(f"/api/leave/balances/{team.dev.id}").status_code == 403
    login(team.lead.email, team.lead.password)
    assert client.get("/api/leave/requests").json()["total"] == 1


def test_fr_core_08_unpaid_leave_has_no_limit_and_is_counted_for_payroll(client, team, types, login, db):
    login(team.dev.email, team.dev.password)
    request_id = request_leave(client, types["UNPAID"], MONDAY, FRIDAY).json()["id"]
    assert balance(client, "UNPAID")["available"] is None
    login(team.lead.email, team.lead.password)
    client.post(f"/api/leave/requests/{request_id}/approve", json={})

    days = sum(leave.unpaid_leave_days(db, team.dev.id, d.year, d.month)
               for d in {MONDAY.replace(day=1), FRIDAY.replace(day=1)})
    assert days == 5
