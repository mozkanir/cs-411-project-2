"""Document intake: from a medical report to a leave request (FR-AI-13, FR-AI-14, NFR-PRV-12, NFR-SEC-07)."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from app.ai.workflows import intake
from app.ai.workflows.definitions import WorkflowCatalog
from app.ai.workflows.extraction import minimise
from app.ai.workflows.models import IntakeDocument
from app.database import utcnow
from app.main import register_event_subscriptions
from app.platform.audit.models import AuditLog

FIRST = date(date.today().year + 1, 3, 1)
FIRST += timedelta(days=(7 - FIRST.weekday()) % 7)  # a Monday
LAST = FIRST + timedelta(days=2)


def german(day: date) -> str:
    return f"{day:%d.%m.%Y}"


REPORT = f"""Ankara City Hospital
Patient: Deniz Test, born 01.02.1990, national ID 10000000146
Diagnosis: acute bronchitis (J20.9)
Rest for 3 days because of acute bronchitis (J20.9) from {german(FIRST)} to {german(LAST)}.
Treatment: antibiotics for 5 days
Report date: {german(FIRST)}
"""
SECRETS = ("Deniz", "1990", "10000000146", "bronchitis", "J20", "20.9", "antibiotics", "5 days")
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


@pytest.fixture
def upload(client):
    def _upload(content=REPORT.encode(), name="report.txt", status=201):
        response = client.post("/api/intake-documents", files={"file": (name, content, "application/octet-stream")})
        assert response.status_code == status, response.text
        return response.json()
    return _upload


@pytest.fixture
def verify(client):
    def _verify(document, status=200, **changes):
        body = {"start_date": str(FIRST), "end_date": str(LAST), "issuer": "Ankara City Hospital"} | changes
        response = client.post(f"/api/intake-documents/{document['id']}/verify", json=body)
        assert response.status_code == status, response.text
        return response.json()
    return _verify


# ---------- NFR-PRV-12: what leaves the system ----------

def test_nfr_prv_12_only_dates_days_and_the_institution_reach_the_model(company, as_person, upload, model):
    as_person(company.dev)
    model.says(f'{{"start_date": "{FIRST}", "end_date": null, "rest_days": 3, "issuer": "Ankara City Hospital"}}')
    document = upload()
    assert document["extracted"] == {"start_date": str(FIRST), "end_date": str(LAST), "rest_days": 3,
                                     "issuer": "Ankara City Hospital"}
    assert "Rest for 3 days" in model.sent and german(FIRST) in model.sent
    for secret in SECRETS:
        assert secret not in model.sent, secret


@pytest.mark.parametrize("line", [
    "Tanı: Depresyon, 10 gün", "Dr. Ali Veli, Oncology Clinic", "Psychiatric Hospital of Ankara", "Hasta adı: Ayşe Kaya",
    "Doğum tarihi: 01.02.1990", "The patient has recovered from pneumonia.", "Surgery on 03.12.2026",
])
def test_nfr_prv_12_lines_with_health_or_personal_data_are_dropped(line):
    assert minimise(line) == ""


@pytest.mark.parametrize("line, sent", [
    ("10 günlük istirahat uygundur, depresyon nedeniyle", "10 günlük istirahat uygundur, _"),
    ("Unfit for work from 2026-12-07 until 2026-12-09 (F32.1)", "Unfit for work from 2026-12-07 until 2026-12-09 (_)"),
])
def test_nfr_prv_12_unknown_words_and_codes_are_masked(line, sent):
    assert minimise(line) == sent


def test_nfr_prv_12_a_report_without_dates_is_not_sent_at_all(company, as_person, upload, model):
    as_person(company.dev)
    assert upload(b"The patient has influenza and needs to drink a lot of tea.")["extracted"]["start_date"] is None
    assert model.payloads == []


# ---------- FR-AI-13: extraction ----------

def test_fr_ai_13_fields_are_read_offline_too(company, as_person, upload):
    as_person(company.dev)
    document = upload()
    assert document["offline"] is True and document["status"] == "to_verify"
    assert (document["extracted"]["start_date"], document["extracted"]["end_date"]) == (str(FIRST), str(LAST))
    assert document["extracted"]["issuer"] == "Ankara City Hospital"


@pytest.mark.parametrize("examined", [FIRST - timedelta(days=4), FIRST])
def test_fr_ai_13_an_examination_date_is_not_taken_for_the_rest_period(company, as_person, upload, examined):
    as_person(company.dev)
    report = (f"Kordon Medical Centre\nMedical report\n\nExamination date: {german(examined)}\n"
              f"Diagnosis: acute gastroenteritis (A09)\n"
              f"Rest is recommended from {german(FIRST)} to {german(LAST)} (3 days).\n")
    extracted = upload(report.encode())["extracted"]
    assert (extracted["start_date"], extracted["end_date"], extracted["rest_days"]) == (str(FIRST), str(LAST), 3)


@pytest.mark.parametrize("said", ["not JSON", '{"start_date": "soon"}', '{"rest_days": -4}', '["a list"]'])
def test_fr_ai_13_invalid_output_of_the_model_is_replaced_by_the_rules(company, as_person, upload, model, said):
    as_person(company.dev)
    model.says(said)  # the primary model
    model.says(said)  # the fallback model
    document = upload()
    assert document["offline"] is True and document["extracted"]["start_date"] == str(FIRST)


def test_fr_ai_13_a_photo_is_filled_in_by_the_person(company, as_person, upload, verify):
    as_person(company.dev)
    document = upload(PNG, "photo.png")
    assert document["extracted"]["start_date"] is None
    assert verify(document)["instance_id"]


# ---------- FR-AI-14: from the document to the leave request ----------

def test_fr_ai_14_sick_leave_from_a_report(client, db, company, as_person, upload, verify):
    as_person(company.dev)
    document = verify(upload(), end_date=str(FIRST + timedelta(days=1)))  # the person corrects the last day
    assert document["status"] == "verified"
    mine = client.get("/api/leave/requests", params={"mine": True}).json()
    assert mine["total"] == 0  # HR compares the dates first

    as_person(company.lead)  # health data stays with HR: the manager sees the leave request later
    assert client.get("/api/workflows/inbox").json() == []
    assert client.get(f"/api/workflows/instances/{document['instance_id']}").status_code == 404

    as_person(company.hr)
    item = client.get("/api/workflows/inbox").json()[0]
    detail = client.get(f"/api/workflows/instances/{item['id']}").json()
    assert detail["document_id"] == document["id"] and detail["requester_name"] == "Deniz Test"
    assert client.get(f"/api/intake-documents/{document['id']}/file").content == REPORT.encode()
    done = client.post(f"/api/workflows/steps/{item['step_id']}/approve", json={}).json()
    assert done["status"] == "completed"

    as_person(company.dev)
    request = client.get("/api/leave/requests", params={"mine": True}).json()["items"][0]
    assert (request["leave_type_name"], request["status"], request["days"], request["reason"]) \
        == ("Sick Leave", "pending", 2, None)
    as_person(company.lead)  # the existing approval is unchanged
    assert client.post(f"/api/leave/requests/{request['id']}/approve", json={}).status_code == 200


def test_fr_ai_13_a_document_starts_one_workflow(client, company, as_person, upload, verify):
    as_person(company.dev)
    document = upload()
    verify(document)
    verify(document, status=409)
    assert client.delete(f"/api/intake-documents/{document['id']}").status_code == 409
    assert client.get("/api/workflows/instances").json()["total"] == 1


@pytest.mark.parametrize("changes", [
    {"end_date": str(FIRST - timedelta(days=1))}, {"start_date": "x"}, {"end_date": str(FIRST + timedelta(days=30))},
])
def test_fr_ai_13_impossible_dates_are_refused_before_a_workflow_starts(client, company, as_person, upload, verify,
                                                                       changes):
    as_person(company.dev)
    document = upload()
    verify(document, status=422, **changes)
    assert client.get("/api/workflows/instances").json()["total"] == 0
    verify(document)  # the person can correct it


def test_fr_ai_13_nothing_is_lost_when_the_workflow_is_not_available(app, client, company, as_person, upload, verify,
                                                                    tmp_path):
    as_person(company.dev)
    document = upload()
    register_event_subscriptions(WorkflowCatalog(tmp_path))  # an empty folder
    assert "not available" in verify(document, status=409)["detail"]
    assert client.get("/api/intake-documents").json()[0]["status"] == "to_verify"
    register_event_subscriptions(app.state.workflows)
    verify(document)


# ---------- NFR-SEC-07, NFR-PRV-15: files ----------

@pytest.mark.parametrize("name, content", [
    ("report.exe", b"MZ a program"), ("report.pdf", b"no pdf at all"), ("report.png", b"<script>alert(1)</script>"),
    ("report.txt", b""), ("report.html", b"<script>alert(1)</script>"), ("report.pdf", b"%PDF-1.4 damaged"),
])
def test_nfr_sec_07_other_files_are_refused(settings, company, as_person, upload, name, content):
    as_person(company.dev)
    upload(content, name, status=422)
    assert not Path(settings.uploads_path).exists() or not list(Path(settings.uploads_path).iterdir())


def test_nfr_sec_07_files_have_random_names_and_are_sent_as_downloads(client, settings, company, as_person, upload):
    as_person(company.dev)
    document = upload(name="../../evil.txt")
    stored = list(Path(settings.uploads_path).iterdir())
    assert len(stored) == 1 and "evil" not in stored[0].name
    response = client.get(f"/api/intake-documents/{document['id']}/file")
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.delete(f"/api/intake-documents/{document['id']}").status_code == 204
    assert list(Path(settings.uploads_path).iterdir()) == []


def test_nfr_prv_15_documents_are_private_and_their_fields_encrypted(client, db, company, as_person, login, upload,
                                                                    verify):
    as_person(company.dev)
    document = upload()
    url = f"/api/intake-documents/{document['id']}"
    for sign_in in (lambda: as_person(company.lead), lambda: login("admin@hrm.local", "admin12345"),
                    lambda: as_person(company.hr)):  # HR sees the file only when it belongs to a workflow
        sign_in()
        assert client.get(f"{url}/file").status_code == 404
        assert client.delete(url).status_code == 404
        verify(document, status=404)
        assert client.get("/api/intake-documents").json() == []
    stored = str([tuple(row) for row in db.execute(text("SELECT * FROM ai_intake_documents"))])
    log = " ".join(f"{e.action} {e.details}" for e in db.query(AuditLog))
    for secret in ("Ankara", str(LAST), "report.txt", "bronchitis"):
        assert secret not in stored and secret not in log


def test_nfr_prv_15_files_are_deleted_after_the_retention_time(client, db, settings, company, as_person, upload, verify):
    as_person(company.dev)
    old, in_use = upload(), upload()
    verify(in_use)
    for document in db.query(IntakeDocument):
        document.created_at = utcnow() - timedelta(days=settings.ai.workflows.document_days + 1)
    db.commit()
    assert intake.delete_old_files(db, settings) == 1  # the other one belongs to a running workflow
    assert client.get(f"/api/intake-documents/{old['id']}/file").status_code == 404
    assert client.get(f"/api/intake-documents/{in_use['id']}/file").status_code == 200
