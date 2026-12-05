"""Employee records (FR-CORE-01, 02, 03, 05) and privacy rules (NFR-PRV-01…04)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import text

HR_EMAIL = "hr@hrm.local"
TODAY = date.today()


@pytest.fixture
def org(client, make_user, login):
    """An HR user is signed in; returns ids of two departments and three positions."""
    make_user(HR_EMAIL, "hr")
    login(HR_EMAIL)
    eng = client.post("/api/departments", json={"name": "Engineering", "code": "ENG"}).json()
    sales = client.post("/api/departments", json={"name": "Sales", "code": "SAL"}).json()

    def position(title, department, planned=5):
        body = {"title": title, "department_id": department["id"], "planned_headcount": planned}
        return client.post("/api/positions", json=body).json()["id"]

    return {
        "eng": eng["id"], "sales": sales["id"],
        "lead": position("Engineering Lead", eng), "dev": position("Developer", eng),
        "rep": position("Sales Rep", sales, planned=1),
    }


def hire(client, first, last, position_id, manager_id=None, **extra):
    body = {"first_name": first, "last_name": last, "email": f"{first.lower()}@company.com",
            "position_id": position_id, "manager_id": manager_id,
            "hire_date": str(extra.pop("hire_date", TODAY - timedelta(days=365))), **extra}
    response = client.post("/api/employees", json=body)
    assert response.status_code == 201, response.text
    return response.json()


# ---------- FR-CORE-01: profiles ----------

def test_fr_core_01_hr_hires_employee_and_account_is_created(client, org, login):
    created = hire(client, "Ayse", "Kaya", org["dev"], phone="+90 555 111 2233", birth_date="1995-04-02")
    employee = created["employee"]

    assert created["account_created"] and created["temporary_password"]
    assert employee["employee_no"].startswith("E")
    assert (employee["department_name"], employee["position_title"]) == ("Engineering", "Developer")
    assert employee["status"] == "active"

    # The new employee can sign in with the temporary password.
    me = login("ayse@company.com", created["temporary_password"]).json()
    assert "employee" in me["roles"]
    assert client.get("/api/employees/me").json()["id"] == employee["id"]


def test_fr_core_01_existing_account_is_reused_when_hiring(client, org, make_user, login):
    make_user("ayse@company.com", "candidate")
    login(HR_EMAIL)
    created = hire(client, "Ayse", "Kaya", org["dev"])
    assert not created["account_created"] and created["temporary_password"] is None

    login("ayse@company.com")
    assert set(client.get("/api/auth/me").json()["roles"]) == {"candidate", "employee"}


def test_fr_core_01_one_record_per_person(client, org):
    hire(client, "Ayse", "Kaya", org["dev"])
    body = {"first_name": "A", "last_name": "K", "email": "ayse@company.com", "position_id": org["dev"],
            "hire_date": str(TODAY)}
    assert client.post("/api/employees", json=body).status_code == 409


def test_fr_core_01_hr_updates_profile(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    response = client.patch(f"/api/employees/{employee['id']}", json={"phone": "+90 555 000 0000", "address": "Ankara"})
    assert response.status_code == 200
    assert response.json()["address"] == "Ankara"


def test_fr_core_01_position_cannot_exceed_planned_headcount(client, org):
    hire(client, "Ayse", "Kaya", org["rep"])  # Sales Rep has one seat
    body = {"first_name": "Mehmet", "last_name": "Can", "email": "mehmet@company.com",
            "position_id": org["rep"], "hire_date": str(TODAY)}
    assert client.post("/api/employees", json=body).status_code == 409


def test_fr_core_01_only_hr_creates_employees(client, org, make_user, login):
    make_user("emp@hrm.local", "employee")
    login("emp@hrm.local")
    body = {"first_name": "X", "last_name": "Y", "email": "x@company.com", "position_id": org["dev"],
            "hire_date": str(TODAY)}
    assert client.post("/api/employees", json=body).status_code == 403


def test_fr_core_01_termination_blocks_sign_in_and_frees_the_seat(client, org, login):
    created = hire(client, "Ayse", "Kaya", org["rep"])
    employee = created["employee"]
    response = client.post(f"/api/employees/{employee['id']}/terminate",
                           json={"termination_date": str(TODAY), "reason": "Resigned"})
    assert response.status_code == 200
    assert response.json()["status"] == "terminated"

    report = client.get("/api/organization/headcount").json()
    assert next(d for d in report["departments"] if d["code"] == "SAL")["actual"] == 0

    response = client.post("/api/auth/login", json={"email": "ayse@company.com",
                                                    "password": created["temporary_password"]})
    assert response.status_code == 401


def test_fr_core_01_manager_with_reports_cannot_be_terminated(client, org):
    lead = hire(client, "Elif", "Lead", org["lead"])["employee"]
    hire(client, "Ayse", "Kaya", org["dev"], manager_id=lead["id"])
    response = client.post(f"/api/employees/{lead['id']}/terminate",
                           json={"termination_date": str(TODAY), "reason": "Resigned"})
    assert response.status_code == 409


def test_fr_core_01_search_and_filter(client, org):
    hire(client, "Ayse", "Kaya", org["dev"])
    hire(client, "Mehmet", "Demir", org["rep"])
    assert client.get("/api/employees", params={"q": "ayse k"}).json()["total"] == 1
    assert client.get("/api/employees", params={"department_id": org["sales"]}).json()["items"][0]["full_name"] \
        == "Mehmet Demir"


def test_fr_core_01_search_ignores_case_and_turkish_letters(client, org):
    hire(client, "Melis", "Çelik", org["dev"])
    hire(client, "Melis", "Kaya", org["dev"], email="melis.kaya@company.com")
    hire(client, "İrem", "Öztürk", org["dev"])
    for query in ("çelik", "ÇELİK", "celik", "melis ç"):
        names = [e["full_name"] for e in client.get("/api/employees", params={"q": query}).json()["items"]]
        assert names == ["Melis Çelik"], query
    assert client.get("/api/employees", params={"q": "irem ozturk"}).json()["total"] == 1
    # Ç sorts with C, not after Z.
    names = [e["full_name"] for e in client.get("/api/employees", params={"q": "melis"}).json()["items"]]
    assert names == ["Melis Çelik", "Melis Kaya"]


# ---------- FR-CORE-02: contracts & job history ----------

def test_fr_core_02_new_contract_ends_the_previous_one(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    url = f"/api/employees/{employee['id']}/contracts"
    first_start = TODAY - timedelta(days=300)
    second_start = TODAY - timedelta(days=30)
    assert client.post(url, json={"contract_type": "permanent", "start_date": str(first_start),
                                  "salary": "50000"}).status_code == 201
    assert client.post(url, json={"contract_type": "permanent", "start_date": str(second_start),
                                  "salary": "60000.50"}).status_code == 201

    contracts = client.get(url).json()
    assert [c["salary"] for c in contracts] == ["60000.50", "50000.00"]
    assert [c["is_current"] for c in contracts] == [True, False]
    assert contracts[1]["end_date"] == str(second_start - timedelta(days=1))


def test_fr_core_02_fixed_term_contract_needs_end_date(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    response = client.post(f"/api/employees/{employee['id']}/contracts",
                           json={"contract_type": "fixed_term", "start_date": str(TODAY), "salary": "1000"})
    assert response.status_code == 422


def test_fr_core_02_position_change_is_recorded_in_job_history(client, org):
    lead = hire(client, "Elif", "Lead", org["lead"])["employee"]
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    change = TODAY - timedelta(days=10)
    response = client.patch(f"/api/employees/{employee['id']}",
                            json={"position_id": org["rep"], "manager_id": lead["id"], "change_date": str(change)})
    assert response.status_code == 200
    assert response.json()["department_name"] == "Sales"

    history = client.get(f"/api/employees/{employee['id']}/history").json()
    assert [h["reason"] for h in history] == ["Transfer", "Hired"]
    assert history[0]["end_date"] is None and history[0]["manager_name"] == "Elif Lead"
    assert history[1]["position_title"] == "Developer"
    assert history[1]["end_date"] == str(change - timedelta(days=1))


# ---------- FR-CORE-03: qualifications & documents ----------

def test_fr_core_03_qualifications(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    url = f"/api/employees/{employee['id']}/qualifications"
    response = client.post(url, json={"kind": "education", "title": "BSc Computer Engineering",
                                      "institution": "Bilkent University", "obtained_on": "2018-06-30"})
    assert response.status_code == 201
    assert client.get(url).json()[0]["institution"] == "Bilkent University"
    assert client.delete(f"{url}/{response.json()['id']}").status_code == 204
    assert client.get(url).json() == []


def test_fr_core_03_documents_upload_download_delete(client, org, settings):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    url = f"/api/employees/{employee['id']}/documents"
    pdf = b"%PDF-1.4 test document"
    response = client.post(url, data={"title": "Diploma", "category": "diploma"},
                           files={"file": ("diploma.pdf", pdf, "application/pdf")})
    assert response.status_code == 201, response.text
    document = response.json()

    download = client.get(f"{url}/{document['id']}")
    assert download.status_code == 200 and download.content == pdf
    # Stored under a random name, not the uploaded file name.
    assert [p.name for p in settings.uploads_path.iterdir()] != ["diploma.pdf"]

    assert client.delete(f"{url}/{document['id']}").status_code == 204
    assert list(settings.uploads_path.iterdir()) == []


def test_fr_core_03_only_allowed_file_types(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    response = client.post(f"/api/employees/{employee['id']}/documents", data={"title": "Script"},
                           files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert response.status_code == 422


# ---------- FR-CORE-05: reporting hierarchy ----------

def test_fr_core_05_people_chart_follows_managers(client, org):
    lead = hire(client, "Elif", "Lead", org["lead"])["employee"]
    hire(client, "Ayse", "Kaya", org["dev"], manager_id=lead["id"])
    hire(client, "Can", "Demir", org["dev"], manager_id=lead["id"])

    chart = client.get("/api/employees/org-chart").json()
    assert [n["full_name"] for n in chart] == ["Elif Lead"]
    assert [n["full_name"] for n in chart[0]["reports"]] == ["Ayse Kaya", "Can Demir"]


def test_fr_core_05_reporting_line_cannot_loop(client, org):
    lead = hire(client, "Elif", "Lead", org["lead"])["employee"]
    dev = hire(client, "Ayse", "Kaya", org["dev"], manager_id=lead["id"])["employee"]
    assert client.patch(f"/api/employees/{lead['id']}", json={"manager_id": dev["id"]}).status_code == 422
    assert client.patch(f"/api/employees/{lead['id']}", json={"manager_id": lead["id"]}).status_code == 422


def test_fr_core_05_manager_is_notified_of_new_report(client, org, login):
    created = hire(client, "Elif", "Lead", org["lead"])
    hire(client, "Ayse", "Kaya", org["dev"], manager_id=created["employee"]["id"])
    login("elif@company.com", created["temporary_password"])
    titles = [n["title"] for n in client.get("/api/notifications").json()["items"]]
    assert "New team member" in titles


def test_fr_core_06_actual_headcount_counts_employees(client, org):
    hire(client, "Ayse", "Kaya", org["dev"])
    report = client.get("/api/organization/headcount").json()
    assert report["actual"] == 1
    assert client.delete(f"/api/positions/{org['dev']}").status_code == 409


# ---------- Privacy ----------

def test_nfr_prv_01_sensitive_fields_are_encrypted_at_rest(client, org, db):
    employee = hire(client, "Ayse", "Kaya", org["dev"], national_id="12345678901",
                    iban="TR12 0006 1005 1978 6457 8413 26")["employee"]
    client.post(f"/api/employees/{employee['id']}/contracts",
                json={"contract_type": "permanent", "start_date": str(TODAY), "salary": "75000"})

    national_id, iban = db.execute(text("SELECT national_id, iban FROM employees")).one()
    salary = db.execute(text("SELECT salary FROM contracts")).scalar_one()
    assert "12345678901" not in national_id
    assert "TR12" not in iban
    assert "75000" not in salary


def test_nfr_prv_03_profile_shows_masked_values(client, org):
    employee = hire(client, "Ayse", "Kaya", org["dev"], national_id="12345678901",
                    iban="TR120006100519786457841326")["employee"]
    assert employee["national_id_masked"] == "•••••••8901"
    assert employee["iban_masked"].endswith("1326") and "TR12" not in employee["iban_masked"]
    assert "national_id" not in employee and "iban" not in employee


def test_nfr_prv_02_viewing_sensitive_data_is_audited(client, org, make_user, login):
    employee = hire(client, "Ayse", "Kaya", org["dev"], national_id="12345678901")["employee"]
    data = client.get(f"/api/employees/{employee['id']}/sensitive").json()
    assert data["national_id"] == "12345678901"
    client.get(f"/api/employees/{employee['id']}/contracts")

    make_user("root@hrm.local", "admin")
    login("root@hrm.local")
    entries = client.get("/api/audit", params={"action": "employee."}).json()["items"]
    actions = {e["action"] for e in entries}
    assert {"employee.sensitive_viewed", "employee.contracts_viewed"} <= actions
    assert all("12345678901" not in (e["details"] or "") for e in entries)


def test_nfr_prv_04_employees_see_only_themselves(client, org, login):
    ayse = hire(client, "Ayse", "Kaya", org["dev"])
    can = hire(client, "Can", "Demir", org["dev"])["employee"]
    login("ayse@company.com", ayse["temporary_password"])

    assert client.get(f"/api/employees/{ayse['employee']['id']}").status_code == 200
    assert client.get(f"/api/employees/{can['id']}").status_code == 403
    assert client.get(f"/api/employees/{can['id']}/history").status_code == 403
    assert [e["full_name"] for e in client.get("/api/employees").json()["items"]] == ["Ayse Kaya"]
    # Their own sensitive data and contracts are allowed.
    assert client.get(f"/api/employees/{ayse['employee']['id']}/sensitive").status_code == 200


def test_nfr_prv_04_managers_see_only_direct_reports(client, org, login):
    lead = hire(client, "Elif", "Lead", org["lead"])
    report = hire(client, "Ayse", "Kaya", org["dev"], manager_id=lead["employee"]["id"])["employee"]
    other = hire(client, "Can", "Demir", org["dev"])["employee"]
    login("elif@company.com", lead["temporary_password"])

    assert client.get(f"/api/employees/{report['id']}").status_code == 200
    assert client.get(f"/api/employees/{other['id']}").status_code == 403
    assert {e["full_name"] for e in client.get("/api/employees").json()["items"]} == {"Elif Lead", "Ayse Kaya"}
    # Managers do not see their reports' sensitive data, salaries or documents.
    assert client.get(f"/api/employees/{report['id']}/sensitive").status_code == 403
    assert client.get(f"/api/employees/{report['id']}/contracts").status_code == 403
    assert client.get(f"/api/employees/{report['id']}/documents").status_code == 403


def test_nfr_prv_04_payroll_sees_all_but_cannot_change(client, org, make_user, login):
    employee = hire(client, "Ayse", "Kaya", org["dev"])["employee"]
    make_user("pay@hrm.local", "payroll")
    login("pay@hrm.local")
    assert client.get("/api/employees").json()["total"] == 1
    assert client.get(f"/api/employees/{employee['id']}/contracts").status_code == 200
    assert client.patch(f"/api/employees/{employee['id']}", json={"address": "X"}).status_code == 403


def test_nfr_prv_04_candidates_have_no_access(client, make_user, login):
    make_user("cand@mail.com", "candidate")
    login("cand@mail.com")
    assert client.get("/api/employees").status_code == 403
