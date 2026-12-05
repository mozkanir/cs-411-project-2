"""User administration: FR-PLT-03, FR-PLT-04, NFR-SEC-02."""

NEW_USER = {"email": "mehmet@corp.com", "full_name": "Mehmet Öz", "password": "password123",
            "roles": ["employee", "manager"]}


def test_fr_plt_04_admin_creates_user_with_several_roles(client, as_admin):
    response = client.post("/api/users", json=NEW_USER)

    assert response.status_code == 201
    assert response.json()["roles"] == ["employee", "manager"]


def test_fr_plt_04_user_needs_at_least_one_valid_role(client, as_admin):
    no_roles = client.post("/api/users", json={**NEW_USER, "roles": []})
    bad_role = client.post("/api/users", json={**NEW_USER, "roles": ["superuser"]})

    assert no_roles.status_code == bad_role.status_code == 422


def test_fr_plt_04_admin_changes_roles(client, as_admin):
    user_id = client.post("/api/users", json=NEW_USER).json()["id"]

    response = client.patch(f"/api/users/{user_id}", json={"roles": ["employee", "hr"]})

    assert response.json()["roles"] == ["employee", "hr"]


def test_fr_plt_04_deactivated_user_cannot_log_in_until_reactivated(client, as_admin, login):
    user_id = client.post("/api/users", json=NEW_USER).json()["id"]

    client.post(f"/api/users/{user_id}/deactivate")
    blocked = client.post("/api/auth/login", json={"email": NEW_USER["email"], "password": "password123"})
    login("admin@hrm.local", "admin12345")
    client.post(f"/api/users/{user_id}/reactivate")

    assert blocked.status_code == 401
    login(NEW_USER["email"])


def test_fr_plt_04_admin_cannot_lock_themself_out(client, as_admin):
    me = client.get("/api/auth/me").json()

    deactivate = client.post(f"/api/users/{me['id']}/deactivate")
    drop_admin = client.patch(f"/api/users/{me['id']}", json={"roles": ["employee"]})

    assert deactivate.status_code == drop_admin.status_code == 403


def test_fr_plt_04_admin_searches_users_by_name_and_role(client, as_admin, make_user):
    make_user("ayse.kaya@corp.com", "employee")
    make_user("burak@corp.com", "employee", "manager")

    by_name = client.get("/api/users", params={"q": "kaya"}).json()
    by_role = client.get("/api/users", params={"role": "manager"}).json()

    assert [u["email"] for u in by_name["items"]] == ["ayse.kaya@corp.com"]
    assert [u["email"] for u in by_role["items"]] == ["burak@corp.com"]


def test_fr_plt_03_admin_resets_a_users_password(client, as_admin, make_user, login):
    user = make_user("ayse@corp.com")

    response = client.post(f"/api/users/{user.id}/reset-password", json={"new_password": "temporary99"})

    assert response.status_code == 204
    login("ayse@corp.com", "temporary99")


def test_nfr_sec_02_non_admin_cannot_manage_users(client, make_user, login):
    make_user("hr@corp.com", "employee", "hr")
    login("hr@corp.com")

    assert client.get("/api/users").status_code == 403
    assert client.post("/api/users", json=NEW_USER).status_code == 403
