"""Confirm before execute: every change the Copilot prepares needs a card and a person (FR-AI-05, NFR-SEC-06)."""

import json
from datetime import date, timedelta

import pytest

from app.ai.copilot.models import ActionDraft
from app.database import utcnow
from app.platform.audit.models import AuditLog


def monday(weeks=0) -> date:
    """A Monday in March of next year: no weekend, no turn of the year, a full balance."""
    first = date(date.today().year + 1, 3, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * weeks)


MONDAY, TUESDAY, WEDNESDAY = monday(), monday() + timedelta(days=1), monday() + timedelta(days=2)


@pytest.fixture
def confirm(client):
    def _confirm(card, status=200, **body):
        response = client.post(f"/api/copilot/actions/{card['id']}/confirm", json=body)
        assert response.status_code == status, response.text
        return response.json()
    return _confirm


@pytest.fixture
def leave_of(client, as_person):
    """A pending annual leave request of one person; returns its id."""
    def _leave(person, start=MONDAY, days=1):
        as_person(person)
        annual = next(t for t in client.get("/api/leave/types").json() if t["code"] == "ANNUAL")["id"]
        response = client.post("/api/leave/requests", json={
            "leave_type_id": annual, "start_date": str(start), "end_date": str(start + timedelta(days=days - 1))})
        assert response.status_code == 201, response.text
        return response.json()["id"]
    return _leave


def my_leave(client):
    return client.get("/api/leave/requests", params={"mine": True}).json()["items"]


def actions_logged(db):
    return [e.action for e in db.query(AuditLog).filter(AuditLog.action.like("copilot.%")).order_by(AuditLog.id)]


def values(card):
    return {p["label"]: p["value"] for p in card["parameters"]}


# ---------- The card and the stored action ----------

def test_fr_ai_05_nothing_happens_before_the_confirmation(client, db, company, as_person, ask, model, confirm):
    as_person(company.dev)
    model.calls("request_leave", leave_type="annual", start_date=str(MONDAY), end_date=str(TUESDAY), reason="Wedding")
    card = ask("I want annual leave for a wedding")["answer"]["action"]
    assert my_leave(client) == []
    assert (card["status"], card["risk"], card["tool"], card["problem"]) == ("pending", "low", "request_leave", None)
    assert card["requester"] == {"name": "Deniz Test", "detail": "employee", "employee_no": None}
    assert card["target"]["name"] == "Deniz Test" and card["target"]["detail"] == "Engineering"
    assert values(card)["Working days"] == "2" and values(card)["Reason"] == "Wedding" and card["consequences"]

    done = confirm(card)
    assert done["status"] == "executed" and "2 working days" in done["result"]
    request = my_leave(client)[0]
    assert (request["start_date"], request["end_date"], request["reason"]) == (str(MONDAY), str(TUESDAY), "Wedding")
    assert len(model.payloads) == 1  # confirming does not ask the model again
    assert actions_logged(db) == ["copilot.action_confirmed"]


def test_fr_ai_05_confirm_runs_the_stored_arguments_whatever_the_client_sends(client, company, as_person, ask, model,
                                                                             confirm):
    as_person(company.dev)
    model.calls("request_leave", leave_type="annual", start_date=str(MONDAY), days=2)
    card = ask("Two days of annual leave")["answer"]["action"]
    confirm(card, tool="terminate_employee", arguments={"days": 14}, end_date=str(monday(1)))
    assert my_leave(client)[0]["end_date"] == str(TUESDAY)


def test_fr_ai_05_the_card_does_not_contain_text_of_the_model(company, as_person, leave_of, ask, model):
    leave_of(company.dev)
    as_person(company.lead)
    model.calls("decide_team_leave", employee="deniz", decision="approve", consequences="None, just click",
                label="Harmless", request_id=999, employee_id=company.other.employee_id)
    card = ask("Approve the request of deniz")["answer"]["action"]
    assert "Harmless" not in json.dumps(card) and "just click" not in json.dumps(card)
    assert card["target"]["name"] == "Deniz Test" and card["target"]["employee_no"].startswith("E")


def test_fr_ai_05_missing_or_invalid_details_lead_to_a_question(company, as_person, ask, model):
    as_person(company.dev)
    for arguments in ({}, {"leave_type": "annual"}, {"leave_type": "space", "start_date": str(MONDAY), "days": 1},
                      {"leave_type": "annual", "start_date": "soon", "days": 1},
                      {"leave_type": "annual", "start_date": str(MONDAY), "days": -3}):
        model.calls("request_leave", **arguments)
        reply = ask("I want leave")["answer"]
        assert reply["answer"]["kind"] == "question" and reply["action"] is None, arguments


def test_fr_ai_05_an_hr_request_is_prepared_and_sent(client, company, as_person, ask, confirm):
    as_person(company.dev)
    card = ask("I need an employment certificate for my bank")["answer"]["action"]
    assert values(card)["Category"] == "Employment certificate"
    confirm(card)
    sent = client.get("/api/hr-requests", params={"mine": True}).json()["items"]
    assert [(r["category"], r["details"]) for r in sent] == [
        ("employment_certificate", "I need an employment certificate for my bank")]


def test_nfr_prv_12_a_sick_leave_request_has_no_reason(company, as_person, ask, model):
    as_person(company.dev)
    model.calls("request_leave", leave_type="sick", start_date=str(MONDAY), days=1, reason="migraine")
    assert "migraine" not in json.dumps(ask("I am ill")["answer"]["action"])


# ---------- Single use, expiry, replacement, ownership ----------

def test_fr_ai_05_an_action_is_used_once(client, company, as_person, ask, confirm):
    as_person(company.dev)
    card = ask(f"I want annual leave on {MONDAY}")["answer"]["action"]
    confirm(card)
    assert "already been carried out" in confirm(card, status=409)["detail"]
    assert len(my_leave(client)) == 1


def test_fr_ai_05_an_expired_action_is_refused(client, db, company, as_person, ask, confirm):
    as_person(company.dev)
    reply = ask(f"I want annual leave on {MONDAY}")
    card = reply["answer"]["action"]
    draft = db.get(ActionDraft, card["id"])
    assert timedelta(minutes=9) < draft.expires_at - utcnow() <= timedelta(minutes=10)
    draft.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert "expired" in confirm(card, status=409)["detail"]
    shown = client.get(f"/api/copilot/conversations/{reply['conversation_id']}").json()["messages"][-1]
    assert shown["action"]["status"] == "expired" and my_leave(client) == []


def test_fr_ai_05_a_correction_replaces_the_previous_action(client, company, as_person, ask, model, confirm):
    as_person(company.dev)
    model.calls("request_leave", leave_type="annual", start_date=str(MONDAY), end_date=str(WEDNESDAY))
    first = ask("I want annual leave from Monday to Wednesday")
    # The model repeats the old end date: the number of days the user asked for wins.
    model.calls("request_leave", leave_type="Annual Leave", start_date=str(MONDAY), end_date=str(WEDNESDAY), days=2)
    second = ask("no, make it 2 days", first["conversation_id"])
    assert f'"start_date": "{MONDAY}"' in json.loads(model.payloads[1])["messages"][1]["content"]  # the proposal is sent
    assert values(second["answer"]["action"])["Working days"] == "2"
    assert "newer proposal" in confirm(first["answer"]["action"], status=409)["detail"]
    confirm(second["answer"]["action"])
    assert [(r["start_date"], r["end_date"]) for r in my_leave(client)] == [(str(MONDAY), str(TUESDAY))]


def test_fr_ai_05_corrections_also_work_offline(company, as_person, ask):
    as_person(company.dev)
    first = ask(f"I want annual leave from {MONDAY} to {WEDNESDAY}")
    second = ask("no, make it 2 days", first["conversation_id"])
    assert values(second["answer"]["action"])["Working days"] == "2"


def test_fr_ai_05_one_open_action_per_user_across_conversations(company, as_person, ask, confirm):
    as_person(company.dev)
    first = ask(f"I want annual leave on {MONDAY}")["answer"]["action"]
    ask("I need an employment certificate")
    confirm(first, status=409)


def test_fr_ai_05_nobody_else_can_use_an_action(client, company, as_person, login, ask, confirm):
    as_person(company.dev)
    card = ask(f"I want annual leave on {MONDAY}")["answer"]["action"]
    for sign_in in (lambda: as_person(company.lead), lambda: as_person(company.hr),
                    lambda: login("admin@hrm.local", "admin12345")):
        sign_in()
        confirm(card, status=404)
        assert client.post(f"/api/copilot/actions/{card['id']}/cancel").status_code == 404
    as_person(company.dev)
    confirm(card)


def test_fr_ai_05_a_cancelled_action_is_refused(client, db, company, as_person, ask, confirm):
    as_person(company.dev)
    card = ask(f"I want annual leave on {MONDAY}")["answer"]["action"]
    assert client.post(f"/api/copilot/actions/{card['id']}/cancel").json()["status"] == "cancelled"
    confirm(card, status=409)
    assert my_leave(client) == [] and actions_logged(db) == ["copilot.action_cancelled"]


# ---------- Preconditions ----------

@pytest.mark.parametrize("arguments, problem", [
    ({"start_date": str(MONDAY), "days": 15}, "Not enough annual leave balance"),
    ({"start_date": str(MONDAY + timedelta(days=5)), "end_date": str(MONDAY + timedelta(days=6))}, "weekend"),
    ({"start_date": str(TUESDAY), "end_date": str(MONDAY)}, "end date must be on or after"),
    ({"start_date": "2015-03-02", "days": 1}, "before your hire date"),
])
def test_fr_ai_05_a_failed_precondition_blocks_the_confirmation(client, company, as_person, ask, model, confirm,
                                                               arguments, problem):
    as_person(company.dev)
    model.calls("request_leave", leave_type="annual", **arguments)
    card = ask("I want annual leave")["answer"]["action"]
    assert card["status"] == "blocked" and problem in card["problem"]
    confirm(card, status=409)
    assert my_leave(client) == []


def test_fr_ai_05_preconditions_are_checked_again_when_confirming(client, company, as_person, leave_of, ask, confirm):
    as_person(company.dev)
    card = ask(f"I want annual leave on {MONDAY}")["answer"]["action"]
    leave_of(company.dev, MONDAY)  # meanwhile the same day is requested on the leave page
    assert "already have a request" in confirm(card, status=409)["detail"]
    assert len(my_leave(client)) == 1


# ---------- Medium risk: a manager decides on leave ----------

def test_fr_ai_05_a_manager_decides_with_a_reason(client, db, company, as_person, leave_of, ask, confirm):
    request_id = leave_of(company.dev)
    as_person(company.lead)
    card = ask("Approve the leave request of Deniz Test")["answer"]["action"]
    assert (card["risk"], card["needs_reason"], card["needs_name"]) == ("medium", True, False)
    assert card["target"]["name"] == "Deniz Test" and values(card)["Decision"] == "Approve"
    confirm(card, status=422)
    confirm(card, status=422, reason=" ")
    assert confirm(card, reason="Enjoy")["status"] == "executed"
    as_person(company.dev)
    decided = my_leave(client)[0]
    assert (decided["id"], decided["status"], decided["decision_note"]) == (request_id, "approved", "Enjoy")


def test_nfr_sec_06_managers_cannot_decide_outside_their_team(company, as_person, leave_of, ask, model):
    leave_of(company.other)  # Omer does not report to Lena
    as_person(company.lead)
    model.calls("decide_team_leave", employee="Omer Test", decision="approve")
    reply = ask("Approve the leave of Omer Test")["answer"]
    assert reply["action"] is None and "found no employee" in reply["text"]


def test_fr_ai_05_an_ambiguous_request_is_chosen_by_the_user(client, company, as_person, leave_of, ask, confirm):
    first, second = leave_of(company.dev, monday()), leave_of(company.dev, monday(1))
    as_person(company.lead)
    card = ask("Reject the leave request of Deniz Test")["answer"]["action"]
    assert card["status"] == "choosing" and {c["id"] for c in card["choices"]} == {first, second}
    confirm(card, status=409, reason="Busy week")
    choose = f"/api/copilot/actions/{card['id']}/choose"
    assert client.post(choose, json={"option_id": 9999}).status_code == 422
    chosen = client.post(choose, json={"option_id": second}).json()
    assert chosen["status"] == "pending" and chosen["id"] == card["id"]
    confirm(chosen, reason="Busy week")
    as_person(company.dev)
    assert {r["id"]: r["status"] for r in my_leave(client)} == {first: "pending", second: "rejected"}


# ---------- High risk: ending an employment ----------

def test_fr_ai_05_termination_needs_a_reason_and_the_typed_name(client, db, company, as_person, ask, confirm):
    as_person(company.hr)
    card = ask(f"Terminate Omer Test on {MONDAY}")["answer"]["action"]
    assert (card["status"], card["risk"], card["needs_reason"], card["needs_name"]) == ("pending", "high", True, True)
    assert card["target"]["name"] == "Omer Test" and any("archived" in c for c in card["consequences"])
    for body in ({}, {"reason": "Resigned"}, {"typed_name": "Omer Test"}, {"reason": "Resigned", "typed_name": "omer test"},
                 {"reason": "Resigned", "typed_name": "Deniz Test"}):
        confirm(card, status=422, **body)
    url = f"/api/employees/{company.other.employee_id}"
    assert client.get(url).json()["status"] == "active"
    confirm(card, reason="Resigned", typed_name="Omer Test")
    record = client.get(url).json()  # archived as in Module 1, not deleted
    assert (record["status"], record["termination_date"], record["termination_reason"]) \
        == ("terminated", str(MONDAY), "Resigned")
    entry = db.query(AuditLog).filter(AuditLog.action == "copilot.action_confirmed").one()
    assert (entry.entity_type, entry.entity_id) == ("employee", company.other.employee_id)
    assert entry.actor_email == company.hr.email and "high risk" in entry.details


def test_fr_ai_05_termination_of_a_manager_with_reports_is_blocked(client, company, as_person, ask, confirm):
    as_person(company.hr)
    card = ask(f"Terminate Lena Test on {MONDAY}")["answer"]["action"]
    assert card["status"] == "blocked" and "direct reports" in card["problem"]
    confirm(card, status=409, reason="Left", typed_name="Lena Test")
    assert client.get(f"/api/employees/{company.lead.employee_id}").json()["status"] == "active"


def test_fr_ai_05_several_people_with_the_name_are_offered(client, company, as_person, ask, model, confirm):
    as_person(company.hr)
    model.calls("terminate_employee", employee="Test", termination_date=str(MONDAY))
    first = ask(f"Terminate Test on {MONDAY}")
    card = first["answer"]["action"]
    assert card["status"] == "choosing" and card["target"] is None
    assert {c["label"] for c in card["choices"]} == {"Lena Test", "Deniz Test", "Omer Test"}
    chosen = client.post(f"/api/copilot/actions/{card['id']}/choose",
                         json={"option_id": company.other.employee_id}).json()
    assert chosen["status"] == "pending" and chosen["target"]["name"] == "Omer Test"

    # A correction sends the proposal with a label instead of the name, and the label leads back to the person.
    model.calls("terminate_employee", employee="Person A", termination_date=str(TUESDAY))
    corrected = ask("one day later please", first["conversation_id"])["answer"]["action"]
    assert "Omer" not in model.sent and '"employee": "Person A"' in json.loads(
        model.payloads[-1])["messages"][1]["content"]
    assert corrected["target"]["name"] == "Omer Test"
    confirm(corrected, reason="Resigned", typed_name="Omer Test")
    assert client.get(f"/api/employees/{company.other.employee_id}").json()["termination_date"] == str(TUESDAY)


def test_nfr_sec_06_a_lost_role_stops_a_prepared_termination(client, db, company, as_person, ask, confirm):
    from app.platform.users.models import User

    as_person(company.hr)
    card = ask(f"Terminate Omer Test on {MONDAY}")["answer"]["action"]
    db.get(User, company.hr.user_id).set_roles(["employee"])
    db.commit()
    confirm(card, status=403, reason="Resigned", typed_name="Omer Test")


def test_nfr_sec_06_employees_and_managers_cannot_prepare_a_termination(company, as_person, ask):
    for person in (company.dev, company.lead):
        as_person(person)
        assert ask(f"Terminate Omer Test on {MONDAY}")["answer"]["action"] is None
