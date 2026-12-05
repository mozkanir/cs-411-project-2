"""Organization & positions (FR-CORE-04, FR-CORE-05, FR-CORE-06)."""

import pytest

HR_EMAIL = "hr@hrm.local"


@pytest.fixture
def as_hr(make_user, login):
    make_user(HR_EMAIL, "hr")
    login(HR_EMAIL)


def create_department(client, name, code, parent_id=None):
    response = client.post("/api/departments", json={"name": name, "code": code, "parent_id": parent_id})
    assert response.status_code == 201, response.text
    return response.json()


def create_position(client, title, department_id, planned=1):
    response = client.post("/api/positions",
                           json={"title": title, "department_id": department_id, "planned_headcount": planned})
    assert response.status_code == 201, response.text
    return response.json()


# ---------- FR-CORE-04: departments & positions ----------

def test_fr_core_04_hr_creates_department_hierarchy(client, as_hr):
    company = create_department(client, "Company", "co")
    engineering = create_department(client, "Engineering", "ENG", parent_id=company["id"])

    assert company["code"] == "CO"  # codes are normalised to upper case
    assert engineering["parent_id"] == company["id"]
    assert len(client.get("/api/departments").json()) == 2


def test_fr_core_04_department_name_and_code_are_unique(client, as_hr):
    create_department(client, "Engineering", "ENG")
    assert client.post("/api/departments", json={"name": "engineering", "code": "ENG2"}).status_code == 409
    assert client.post("/api/departments", json={"name": "Platform", "code": "eng"}).status_code == 409


def test_fr_core_04_parent_must_exist(client, as_hr):
    response = client.post("/api/departments", json={"name": "Orphan", "code": "ORP", "parent_id": 999})
    assert response.status_code == 422


def test_fr_core_04_department_cannot_be_moved_under_its_own_subtree(client, as_hr):
    a = create_department(client, "Alpha", "AA")
    b = create_department(client, "Beta", "BB", parent_id=a["id"])
    c = create_department(client, "Gamma", "CC", parent_id=b["id"])

    assert client.patch(f"/api/departments/{a['id']}", json={"parent_id": a["id"]}).status_code == 422
    assert client.patch(f"/api/departments/{a['id']}", json={"parent_id": c["id"]}).status_code == 422
    # moving to the top level is allowed
    response = client.patch(f"/api/departments/{c['id']}", json={"parent_id": None})
    assert response.status_code == 200
    assert response.json()["parent_id"] is None


def test_fr_core_04_department_with_children_or_positions_cannot_be_deleted(client, as_hr):
    parent = create_department(client, "Parent", "PAR")
    child = create_department(client, "Child", "CHI", parent_id=parent["id"])
    position = create_position(client, "Engineer", child["id"])

    assert client.delete(f"/api/departments/{parent['id']}").status_code == 409
    assert client.delete(f"/api/departments/{child['id']}").status_code == 409

    assert client.delete(f"/api/positions/{position['id']}").status_code == 204
    assert client.delete(f"/api/departments/{child['id']}").status_code == 204
    assert client.delete(f"/api/departments/{parent['id']}").status_code == 204


def test_fr_core_04_position_title_unique_within_department(client, as_hr):
    eng = create_department(client, "Engineering", "ENG")
    sales = create_department(client, "Sales", "SAL")
    create_position(client, "Team Lead", eng["id"])
    create_position(client, "Team Lead", sales["id"])  # same title in another department is fine

    response = client.post("/api/positions", json={"title": "team lead", "department_id": eng["id"]})
    assert response.status_code == 409


def test_fr_core_04_position_update_and_filter(client, as_hr):
    eng = create_department(client, "Engineering", "ENG")
    sales = create_department(client, "Sales", "SAL")
    position = create_position(client, "Engineer", eng["id"], planned=2)

    response = client.patch(f"/api/positions/{position['id']}", json={"planned_headcount": 5, "grade": "L3"})
    assert response.status_code == 200
    assert response.json()["planned_headcount"] == 5
    assert response.json()["department_name"] == "Engineering"

    assert len(client.get("/api/positions", params={"department_id": eng["id"]}).json()) == 1
    assert client.get("/api/positions", params={"department_id": sales["id"]}).json() == []


def test_fr_core_04_changes_are_audited(client, as_hr, make_user, login):
    eng = create_department(client, "Engineering", "ENG")
    create_position(client, "Engineer", eng["id"])

    make_user("root@hrm.local", "admin")
    login("root@hrm.local")
    actions = [e["action"] for e in client.get("/api/audit").json()["items"]]
    assert "department.created" in actions
    assert "position.created" in actions


def test_fr_core_04_only_hr_can_change_the_organization(client, make_user, login):
    make_user("emp@hrm.local", "employee", "manager")
    login("emp@hrm.local")
    assert client.post("/api/departments", json={"name": "X", "code": "XX"}).status_code == 403
    assert client.get("/api/departments").status_code == 200  # but can read it


def test_fr_core_04_candidates_cannot_see_the_organization(client, make_user, login):
    make_user("cand@mail.com", "candidate")
    login("cand@mail.com")
    assert client.get("/api/departments").status_code == 403
    assert client.get("/api/departments/tree").status_code == 403


# ---------- FR-CORE-05: organization chart ----------

def test_fr_core_05_tree_nests_departments_with_position_totals(client, as_hr):
    company = create_department(client, "Company", "CO")
    eng = create_department(client, "Engineering", "ENG", parent_id=company["id"])
    create_department(client, "Sales", "SAL", parent_id=company["id"])
    create_department(client, "Backend", "BE", parent_id=eng["id"])
    create_position(client, "Engineer", eng["id"], planned=3)
    create_position(client, "Manager", eng["id"], planned=1)

    tree = client.get("/api/departments/tree").json()
    assert [n["code"] for n in tree] == ["CO"]
    children = {n["code"]: n for n in tree[0]["children"]}
    assert set(children) == {"ENG", "SAL"}
    assert children["ENG"]["position_count"] == 2
    assert children["ENG"]["planned_headcount"] == 4
    assert [n["code"] for n in children["ENG"]["children"]] == ["BE"]


# ---------- FR-CORE-06: headcount ----------

def test_fr_core_06_headcount_report_shows_planned_and_vacant(client, as_hr):
    eng = create_department(client, "Engineering", "ENG")
    sales = create_department(client, "Sales", "SAL")
    create_position(client, "Engineer", eng["id"], planned=3)
    create_position(client, "Account Executive", sales["id"], planned=2)

    report = client.get("/api/organization/headcount").json()
    assert (report["planned"], report["actual"], report["vacant"]) == (5, 0, 5)
    by_code = {d["code"]: d for d in report["departments"]}
    assert by_code["ENG"]["vacant"] == 3
    assert [v["title"] for v in report["vacancies"]] == ["Engineer", "Account Executive"]


def test_fr_core_06_headcount_is_for_hr_and_executives(client, make_user, login):
    make_user("exec@hrm.local", "executive")
    login("exec@hrm.local")
    assert client.get("/api/organization/headcount").status_code == 200

    make_user("emp@hrm.local", "employee")
    login("emp@hrm.local")
    assert client.get("/api/organization/headcount").status_code == 403
