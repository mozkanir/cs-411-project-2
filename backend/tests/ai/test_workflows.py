"""Workflow automation: definitions, engine, inbox, escalation, events (FR-AI-08…12, FR-AI-14, NFR-REL-06, NFR-MOD-09)."""

import asyncio
import dataclasses
from datetime import date, timedelta

import pytest

from app.ai.workflows import actions, engine, ticker
from app.ai.workflows.definitions import WorkflowCatalog, duration, fill, parse
from app.ai.workflows.models import WorkflowInstance, WorkflowStep
from app.config import BACKEND_DIR, Settings
from app.database import utcnow
from app.errors import Conflict
from app.main import register_event_subscriptions
from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification

ADMIN = ("admin@hrm.local", "admin12345")
LAPTOP = {"item": "Laptop", "details": "14 inch", "needed_by": "2030-01-15", "reason": "My old one is broken"}


@pytest.fixture
def start(client):
    def _start(workflow="equipment_access", status=201, **data):
        response = client.post("/api/workflows/instances", json={"workflow": workflow, "data": data or LAPTOP})
        assert response.status_code == status, response.text
        return response.json()
    return _start


@pytest.fixture
def decide(client):
    """Decide on the only entry in the inbox of the signed-in user."""
    def _decide(approve=True, comment=None, status=200):
        items = client.get("/api/workflows/inbox").json()
        assert len(items) == 1, items
        response = client.post(f"/api/workflows/steps/{items[0]['step_id']}/{'approve' if approve else 'reject'}",
                               json={"comment": comment})
        assert response.status_code == status, response.text
        return response.json()
    return _decide


@pytest.fixture
def install(app, client, tmp_path):
    """Use one YAML text as the only definition of the running application."""
    def _install(source):
        folder = tmp_path / "definitions"
        folder.mkdir(exist_ok=True)
        (folder / "test.yaml").write_text(source, encoding="utf-8")
        app.state.workflows = WorkflowCatalog(folder)
        assert app.state.workflows.files[0].errors == []
        register_event_subscriptions(app.state.workflows)
    return _install


def make_due(db, instance_id):
    """Let the time of the waiting step pass."""
    past = utcnow() - timedelta(seconds=1)
    db.get(WorkflowInstance, instance_id, populate_existing=True).wake_at = past
    for step in db.query(WorkflowStep).filter_by(instance_id=instance_id, status="waiting").populate_existing():
        step.due_at = past
    db.commit()


def history(detail):
    return [(s["title"], s["status"]) for s in detail["history"]]


# ---------- FR-AI-08, NFR-MOD-09: definitions ----------

SIMPLE = """
key: simple
name: A simple workflow
description: For tests
start_roles: [employee]
fields:
  - {name: amount, label: Amount, type: number}
  - {name: day, label: Day, type: date}
  - {name: colleague, label: Colleague, type: employee, required: false}
steps:
  - {id: check, type: condition, title: "Is it expensive?", field: amount, operator: greater_than, value: 100, else: tell}
  - {id: approve, type: approval, title: Approve it, approver: "role:hr"}
  - {id: tell, type: notify, title: Tell them, to: requester, message: "{amount} is fine"}
"""


def test_fr_ai_08_shipped_definitions_are_valid():
    catalog = WorkflowCatalog(Settings().workflows_path)
    assert {d.key for d in catalog.definitions} == {"equipment_access", "internal_transfer", "sick_leave_intake"}
    assert all(f.errors == [] for f in catalog.files)
    for definition in catalog.definitions:  # a running workflow keeps a copy that reads back exactly
        copy = definition.model_dump_json(by_alias=True, exclude_none=True)
        assert type(definition).model_validate_json(copy) == definition


@pytest.mark.parametrize("old, new, message", [
    ("else: tell", "else: nowhere", "not a later step"),
    ("title: Tell them,", "title: Tell them, next: check,", "not a later step"),  # going back could loop for ever
    ("field: amount", "field: price", "no field 'price'"),
    ("value: 100", "value: many", "compared with numbers"),
    ('approver: "role:hr"', 'approver: "role:boss"', "expected requester_manager"),
    ('approver: "role:hr"', 'approver: "field:day"', "must be of the type employee"),
    ('approver: "role:hr"', "approver: requester", "cannot decide on their own"),
    ('approver: "role:hr"', 'approver: "role:hr", timeout: 1d', "belong together"),
    ('approver: "role:hr"', 'approver: "role:hr", timeout: soon, escalate_to: "role:hr"', "a duration looks like"),
    ("{amount} is fine", "{salary} is fine", "no field 'salary'"),
    ("type: notify", "type: shell", "does not match any of the expected tags"),
    ("id: tell", "id: check", "must be unique"),
    ("start_roles: [employee]", "start_roles: []", "nobody can start it"),
    ("start_roles: [employee]", "start_roles: [candidate]", "candidates"),
    ("start_roles: [employee]", "owner: me", "Extra inputs"),
    ("key: simple", "key: [", "not valid YAML"),
])
def test_fr_ai_08_invalid_definitions_are_explained(old, new, message):
    assert parse(SIMPLE)[1] == []
    source = SIMPLE.replace(old, new)
    assert source != SIMPLE
    definition, errors = parse(source)
    assert definition is None and message in " ".join(errors), errors


@pytest.mark.parametrize("step, message", [
    ("action: os.system, with: {command: day}", "is not allowed"),
    ("action: employee.terminate", "is not allowed"),
    ("action: employee.transfer, with: {position: amount, manager: colleague, date: day}, as: approve", "type position"),
    ("action: leave.request, with: {leave_type: {value: ANNUAL}, start_date: day}", "needs exactly the arguments"),
    ("action: leave.request, with: {leave_type: {value: ANNUAL}, start_date: day, end_date: day}, as: approve",
     "always runs as the requester"),
])
def test_nfr_sec_07_only_whitelisted_actions_can_be_used(step, message):
    definition, errors = parse(SIMPLE + f"  - {{id: act, type: action, title: Do it, {step}}}\n")
    assert definition is None and message in " ".join(errors), errors


def test_nfr_sec_07_an_action_of_hr_needs_an_approval_by_hr():
    source = (BACKEND_DIR / "workflows" / "internal_transfer.yaml").read_text(encoding="utf-8")
    for changed in (source.replace("as: hr_approval", "as: current_manager"), source.replace("as: hr_approval", ""),
                    source.replace("as: hr_approval", "as: tell_new_manager")):
        definition, errors = parse(changed)
        assert definition is None and "needs 'as: <an earlier approval by role:hr>'" in " ".join(errors)


def test_fr_ai_08_texts_and_durations_are_data_not_code():
    assert [duration(d).total_seconds() for d in ("30s", "1m", "2h", "3d")] == [30, 60, 7200, 259200]
    assert fill("{a} {b.__class__} {c}", {"a": "{c}", "c": "x"}) == "{c} {b.__class__} x"


def test_fr_ai_08_a_broken_file_does_not_affect_the_others(tmp_path):
    (tmp_path / "a.yaml").write_text(SIMPLE, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(SIMPLE, encoding="utf-8")  # the same key
    (tmp_path / "c.yaml").write_text("- just a list", encoding="utf-8")
    catalog = WorkflowCatalog(tmp_path)
    assert [d.key for d in catalog.definitions] == ["simple"]
    assert [bool(f.errors) for f in catalog.files] == [False, True, True]


def test_fr_ai_08_hr_views_and_checks_definitions(client, company, as_person):
    as_person(company.dev)
    assert client.get("/api/workflows/definitions").status_code == 403
    assert client.post("/api/workflows/definitions/check", json={"source": SIMPLE}).status_code == 403
    assert {w["key"] for w in client.get("/api/workflows").json()} == {"equipment_access", "internal_transfer"}
    as_person(company.hr)
    files = client.get("/api/workflows/definitions").json()
    assert len(files) == 3 and "approver: requester_manager" in files[0]["source"]
    assert files[2]["events"] == ["document.verified"]
    assert client.post("/api/workflows/definitions/check", json={"source": SIMPLE}).json()["valid"] is True
    checked = client.post("/api/workflows/definitions/check", json={"source": "key: x"}).json()
    assert checked["valid"] is False and checked["errors"]


# ---------- FR-AI-14: equipment & system access ----------

def test_fr_ai_14_equipment_goes_from_manager_to_it_to_hr(client, db, company, as_person, login, start, decide):
    as_person(company.dev)
    started = start()
    assert (started["status"], started["waiting_for"], started["step_title"]) \
        == ("running", "Lena Test", "Approve the request")
    assert started["fields"][0] == {"label": "What do you need?", "value": "Laptop"}
    assert client.get("/api/workflows/inbox").json() == []

    as_person(company.lead)
    assert decide(comment="Fine")["waiting_for"] == "IT / Administration"
    assert client.get("/api/workflows/inbox").json() == []
    login(*ADMIN)
    assert decide()["waiting_for"] == "HR"
    as_person(company.hr)
    done = decide()
    assert done["status"] == "completed" and done["finished_at"]
    assert history(done) == [
        ("Approve the request", "approved"), ("Provide the equipment or access", "approved"),
        ("Is it a company asset that HR records?", "done"),
        ("Record the asset or access in the personnel file", "approved"), ("Tell the requester", "done")]
    assert done["history"][0]["decided_by_name"] == "Lena Test" and done["history"][0]["comment"] == "Fine"

    told = [n.body for n in db.query(Notification).filter_by(user_id=company.dev.user_id)]
    assert "Laptop (14 inch) is ready for you." in told and "Your request was completed." in told


def test_fr_ai_14_a_condition_skips_a_step(company, as_person, login, start, decide):
    as_person(company.dev)
    start(**LAPTOP | {"item": "Accessory"})
    as_person(company.lead)
    decide()
    login(*ADMIN)
    assert decide()["status"] == "completed"


def test_fr_ai_12_every_transition_is_audited_without_content(db, company, as_person, start, decide):
    as_person(company.dev)
    start()
    as_person(company.lead)
    decide(approve=False, status=422)  # a rejection needs a reason
    rejected = decide(approve=False, comment="No budget left")
    assert rejected["status"] == "rejected"
    entries = db.query(AuditLog).filter(AuditLog.action.like("workflow.%")).order_by(AuditLog.id).all()
    assert [(e.action, e.actor_email) for e in entries] == [
        ("workflow.started", company.dev.email), ("workflow.waiting", "system"),
        ("workflow.step_rejected", company.lead.email), ("workflow.rejected", company.lead.email)]
    assert all(e.entity_id == rejected["id"] for e in entries)
    assert not any(word in (e.details or "") for e in entries for word in ("budget", "Laptop", "broken"))


def test_nfr_prv_15_form_values_and_comments_are_encrypted(db, company, as_person, start, decide):
    from sqlalchemy import text

    as_person(company.dev)
    start()
    as_person(company.lead)
    decide(comment="Because of the knee")
    stored = " ".join(str(tuple(row)) for table in ("ai_workflow_instances", "ai_workflow_steps")
                      for row in db.execute(text(f"SELECT * FROM {table}")))
    assert "14 inch" not in stored and "broken" not in stored and "knee" not in stored


# ---------- FR-AI-09: the form ----------

@pytest.mark.parametrize("change, message", [
    ({"item": None}, "please fill this in"), ({"item": "Yacht"}, "must be one of"), ({"needed_by": "soon"}, "not valid"),
    ({"details": "x" * 201}, "too long"), ({"requester_id": 1}, "Unknown field"),
])
def test_fr_ai_09_the_form_is_checked(company, as_person, start, change, message):
    as_person(company.dev)
    assert message in start(status=422, **LAPTOP | change)["detail"]


def test_fr_ai_09_people_and_positions_in_forms_must_exist(company, as_person, start):
    as_person(company.dev)
    form = {"position": company.lead_position, "new_manager": company.other.employee_id, "start_date": "2030-01-01",
            "reason": "Growth"}
    assert "Position not found" in start("internal_transfer", 422, **form | {"position": 999})["detail"]
    assert "Employee not found" in start("internal_transfer", 422, **form | {"new_manager": 999})["detail"]
    assert "cannot choose yourself" in start("internal_transfer", 422,
                                             **form | {"new_manager": company.dev.employee_id})["detail"]
    start("sick_leave_intake", 404, start_date="2030-01-01", end_date="2030-01-01")  # only an event starts it
    start("unknown", 404)


# ---------- FR-AI-10: who sees and decides ----------

def test_fr_ai_10_only_the_people_involved_see_a_workflow(client, company, as_person, login, start, decide):
    as_person(company.dev)
    started = start()
    url, step = f"/api/workflows/instances/{started['id']}", None
    assert client.get("/api/workflows/instances").json()["total"] == 1
    assert client.get("/api/workflows/instances", params={"scope": "all"}).status_code == 403
    as_person(company.lead)
    step = client.get(url).json()["step_id"]
    assert step

    as_person(company.other)  # a colleague: it does not exist
    assert client.get(url).status_code == 404
    assert client.post(f"{url}/cancel").status_code == 404
    assert client.post(f"/api/workflows/steps/{step}/approve", json={}).status_code == 404
    login(*ADMIN)  # IT is asked later, not now
    assert client.get(url).status_code == 404
    as_person(company.hr)  # HR sees it but is not the one who decides
    assert client.get("/api/workflows/instances", params={"scope": "all"}).json()["total"] == 1
    assert client.get(url).json()["step_id"] is None
    assert client.post(f"/api/workflows/steps/{step}/approve", json={}).status_code == 403
    as_person(company.dev)  # nobody decides on their own request
    assert client.post(f"/api/workflows/steps/{step}/approve", json={}).status_code == 403

    as_person(company.lead)
    decide()
    assert client.post(f"/api/workflows/steps/{step}/approve", json={}).status_code == 409  # only once
    assert client.get(url).status_code == 200  # still visible after the decision


def test_fr_ai_10_lists_tell_requests_of_one_workflow_apart(client, company, as_person, start):
    as_person(company.dev)
    start()
    start(item="Monitor", details="27 inch", needed_by="2030-01-15", reason="A second screen")
    mine = client.get("/api/workflows/instances").json()["items"]
    assert [i["summary"] for i in mine] == ["Monitor · 27 inch", "Laptop · 14 inch"]  # newest first, no reason
    as_person(company.lead)
    assert sorted(i["summary"] for i in client.get("/api/workflows/inbox").json()) \
        == ["Laptop · 14 inch", "Monitor · 27 inch"]


def test_fr_ai_10_a_requester_with_the_role_of_the_approver_is_skipped(client, make_user, login, install, start):
    install(SIMPLE.replace("[employee]", "[hr]"))
    make_user("hr1@hrm.local", "hr")
    make_user("hr2@hrm.local", "hr")
    login("hr1@hrm.local")
    start("simple", amount=500, day="2030-01-01")
    assert client.get("/api/workflows/inbox").json() == []
    login("hr2@hrm.local")
    assert len(client.get("/api/workflows/inbox").json()) == 1


def test_fr_ai_10_without_a_manager_the_request_goes_to_hr(company, as_person, start):
    as_person(company.lead)  # nobody is above Lena
    assert start()["waiting_for"] == "HR"


def test_fr_ai_10_the_requester_can_cancel(client, company, as_person, start):
    as_person(company.dev)
    url = f"/api/workflows/instances/{start()['id']}"
    cancelled = client.post(f"{url}/cancel").json()
    assert cancelled["status"] == "cancelled" and history(cancelled) == [("Approve the request", "cancelled")]
    assert client.post(f"{url}/cancel").status_code == 409
    as_person(company.lead)
    assert client.get("/api/workflows/inbox").json() == []


# ---------- FR-AI-11: deadlines and timers ----------

def test_fr_ai_11_a_missed_deadline_escalates_once(client, db, company, as_person, start, decide):
    as_person(company.dev)
    started = start()
    assert engine.run_due(db) == 0  # two days are left
    make_due(db, started["id"])
    assert engine.run_due(db) == 1
    assert engine.run_due(db) == 0  # an escalated step has no second deadline

    as_person(company.lead)
    assert client.get("/api/workflows/inbox").json() == []
    as_person(company.hr)
    item = client.get("/api/workflows/inbox").json()[0]
    assert item["escalated"] is True and item["due_at"] is None
    after = decide()
    assert history(after)[:3] == [("Approve the request", "escalated"), ("Approve the request", "approved"),
                                  ("Provide the equipment or access", "waiting")]
    assert db.query(Notification).filter_by(title="Overdue: a decision is needed",
                                            user_id=company.hr.user_id).count() == 1


def test_fr_ai_11_timers_wait_for_a_time(db, company, as_person, install, start):
    install(SIMPLE.replace("  - {id: check", "  - {id: pause, type: timer, title: Wait, wait: 2h}\n  - {id: check"))
    as_person(company.dev)
    started = start("simple", amount=5, day="2030-01-01")
    assert history(started) == [("Wait", "waiting")]
    assert timedelta(minutes=119) < db.get(WorkflowInstance, started["id"]).wake_at - utcnow() <= timedelta(hours=2)
    engine.run_due(db)
    make_due(db, started["id"])
    engine.run_due(db)
    db.expire_all()
    assert db.get(WorkflowInstance, started["id"]).status == "completed"


def test_fr_ai_11_the_ticker_runs_while_the_application_runs(app, settings, monkeypatch):
    rounds = []
    monkeypatch.setattr(ticker, "tick", lambda *_args: rounds.append(1))

    async def live(seconds):
        settings.ai.workflows.tick_seconds = seconds
        async with ticker.running(app.state.database, settings):
            await asyncio.sleep(0.2)

    asyncio.run(live(0.01))
    assert len(rounds) >= 2
    rounds.clear()
    asyncio.run(live(0))
    assert rounds == []


# ---------- FR-AI-09: events ----------

NEW_HIRE = """
key: new_hire
name: New hire check
description: For tests
events:
  - {event: employee.hired, requester: manager_user_id, fields: {person: employee_id}}
fields:
  - {name: person, label: New employee, type: employee}
steps:
  - {id: confirm, type: approval, title: "Everything ready?", approver: "role:hr"}
"""


def hire(client, company, name, manager_id):
    response = client.post("/api/employees", json={
        "first_name": name, "last_name": "New", "email": f"{name.lower()}@company.com", "manager_id": manager_id,
        "position_id": company.dev_position, "hire_date": str(date.today())})
    assert response.status_code == 201, response.text


def test_fr_ai_09_an_event_starts_a_workflow_inside_the_publishers_transaction(client, db, company, as_person, install):
    install(NEW_HIRE)
    as_person(company.hr)
    hire(client, company, "Nil", company.lead.employee_id)
    instance = db.query(WorkflowInstance).one()
    assert (instance.started_by, instance.requester_id) == ("employee.hired", company.lead.user_id)
    assert db.query(WorkflowStep).count() == 0  # the hire did not run any step
    engine.run_due(db)
    item = client.get("/api/workflows/inbox").json()[0]
    assert client.get(f"/api/workflows/instances/{item['id']}").json()["fields"] \
        == [{"label": "New employee", "value": "Nil New"}]
    hire(client, company, "Ege", None)  # no manager: nobody to start it for, and the hire works as always
    assert db.query(WorkflowInstance).count() == 1


def test_fr_ai_09_the_shipped_workflows_do_not_react_to_other_modules(client, db, company, as_person):
    as_person(company.hr)
    hire(client, company, "Nil", company.lead.employee_id)
    assert db.query(WorkflowInstance).count() == 0


# ---------- FR-AI-14: internal transfer; NFR-REL-06: actions ----------

@pytest.fixture
def transfer(client, company, as_person, start, decide):
    """Deniz asks to become an engineering lead under Omer; everyone agrees."""
    def _transfer(first_day=None):
        as_person(company.dev)
        started = start("internal_transfer", position=company.lead_position, new_manager=company.other.employee_id,
                        start_date=str(first_day or date.today()), reason="Growth")
        assert started["waiting_for"] == "Lena Test"
        as_person(company.lead)
        assert decide()["waiting_for"] == "Omer Test"
        as_person(company.other)
        assert decide()["waiting_for"] == "HR"
        as_person(company.hr)
        return decide()
    return _transfer


def test_fr_ai_14_a_transfer_changes_the_record_as_the_approving_hr_user(client, db, company, transfer):
    done = transfer()
    assert done["status"] == "completed"
    record = client.get(f"/api/employees/{company.dev.employee_id}").json()
    assert (record["position_title"], record["manager_id"]) == ("Engineering Lead", company.other.employee_id)
    entry = db.query(AuditLog).filter_by(action="employee.updated", entity_id=company.dev.employee_id).one()
    assert entry.actor_email == company.hr.email


def test_fr_ai_14_a_transfer_waits_for_its_first_day(client, db, company, transfer):
    waiting = transfer(date.today() + timedelta(days=20))
    assert waiting["status"] == "running" and waiting["step_title"] == "Wait for the first day in the new position"
    engine.run_due(db)
    assert client.get(f"/api/employees/{company.dev.employee_id}").json()["position_title"] == "Backend Developer"


def test_nfr_rel_06_a_refused_action_stops_the_workflow_and_hr_can_continue(client, db, company, as_person, transfer):
    as_person(company.hr)
    seats = f"/api/positions/{company.lead_position}"
    assert client.patch(seats, json={"planned_headcount": 1}).status_code == 200  # Lena has the only seat
    failed = transfer()
    assert failed["status"] == "failed" and "no open seats" in failed["error"] and failed["can_retry"]
    assert client.get(f"/api/employees/{company.dev.employee_id}").json()["position_title"] == "Backend Developer"
    retry = f"/api/workflows/instances/{failed['id']}/retry"
    as_person(company.dev)
    assert client.post(retry).status_code == 403
    as_person(company.hr)
    assert client.post(retry).json()["status"] == "failed"  # still no seat
    client.patch(seats, json={"planned_headcount": 2})
    assert client.post(retry).json()["status"] == "completed"
    assert client.post(retry).status_code == 409


def test_nfr_rel_06_a_crash_during_an_action_undoes_it_and_it_runs_once(client, db, company, transfer, monkeypatch):
    real = actions.ACTIONS["employee.transfer"]
    calls = []

    def crashes_first(ctx, arguments):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the server was switched off")
        return real.run(ctx, arguments)

    monkeypatch.setitem(actions.ACTIONS, "employee.transfer", dataclasses.replace(real, run=crashes_first))
    stopped = transfer()
    assert stopped["status"] == "running" and "Change position and manager" not in dict(history(stopped))
    make_due(db, stopped["id"])
    engine.run_due(db)
    engine.run_due(db)
    done = client.get(f"/api/workflows/instances/{stopped['id']}").json()
    assert done["status"] == "completed" and len(calls) == 2
    assert [t for t, _ in history(done)].count("Change position and manager") == 1


def test_nfr_rel_06_after_several_crashes_hr_takes_over(client, db, company, transfer, monkeypatch):
    real = actions.ACTIONS["employee.transfer"]
    monkeypatch.setitem(actions.ACTIONS, "employee.transfer",
                        dataclasses.replace(real, run=lambda *_args: 1 / 0))
    instance_id = transfer()["id"]
    for _ in range(engine.MAX_ATTEMPTS):
        make_due(db, instance_id)
        engine.run_due(db)
    stopped = client.get(f"/api/workflows/instances/{instance_id}").json()
    assert stopped["status"] == "failed" and "technical problem" in stopped["error"]


def test_nfr_rel_06_two_engines_cannot_move_the_same_workflow(app, db, company, as_person, start):
    as_person(company.dev)
    instance_id = start()["id"]
    with app.state.database.session_factory() as other:
        mine, theirs = db.get(WorkflowInstance, instance_id), other.get(WorkflowInstance, instance_id)
        engine.finish(other, theirs, "cancelled")
        other.commit()
        mine.wake_at = utcnow()
        from app.ai.workflows.service import _commit
        with pytest.raises(Conflict, match="Someone else"):
            _commit(db)


def test_nfr_sec_06_the_approver_must_still_be_hr_when_the_action_runs(client, db, company, transfer):
    from app.platform.users.models import User

    waiting = transfer(date.today() + timedelta(days=20))
    db.get(User, company.hr.user_id).set_roles(["employee"])
    db.commit()
    make_due(db, waiting["id"])
    engine.run_due(db)
    db.expire_all()
    instance = db.get(WorkflowInstance, waiting["id"])
    assert instance.status == "failed" and "may no longer" in instance.error


def test_nfr_mod_09_a_changed_file_does_not_affect_running_workflows(db, company, as_person, install, start, decide):
    install(SIMPLE)
    as_person(company.dev)
    start("simple", amount=500, day="2030-01-01")
    install(NEW_HIRE)  # the file has been replaced completely
    as_person(company.hr)
    assert decide()["status"] == "completed"
