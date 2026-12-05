"""Audit log: FR-PLT-05."""


def actions(client, **filters):
    return [entry["action"] for entry in client.get("/api/audit", params=filters).json()["items"]]


def test_fr_plt_05_logins_and_failed_logins_are_recorded(client, make_user, as_admin):
    make_user("ayse@corp.com")
    client.post("/api/auth/login", json={"email": "ayse@corp.com", "password": "wrong-password"})

    entries = client.get("/api/audit", params={"action": "auth."}).json()["items"]

    failed = next(e for e in entries if e["action"] == "auth.login_failed")
    assert failed["actor_email"] == "ayse@corp.com"
    assert failed["details"] == "wrong password"
    assert "auth.login" in [e["action"] for e in entries]


def test_fr_plt_05_user_administration_is_recorded(client, as_admin):
    user_id = client.post("/api/users", json={"email": "x@corp.com", "full_name": "X",
                                              "password": "password123", "roles": ["employee"]}).json()["id"]
    client.post(f"/api/users/{user_id}/deactivate")

    recorded = actions(client, action="user.")

    assert {"user.created", "user.deactivated"} <= set(recorded)


def test_fr_plt_05_admin_filters_log_by_actor(client, make_user, login, as_admin):
    make_user("ayse@corp.com")
    login("ayse@corp.com")
    login("admin@hrm.local", "admin12345")

    entries = client.get("/api/audit", params={"actor": "ayse"}).json()["items"]

    assert entries and all(e["actor_email"] == "ayse@corp.com" for e in entries)


def test_fr_plt_05_newest_entries_come_first(client, as_admin):
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "admin@hrm.local", "password": "admin12345"})

    assert actions(client)[0] == "auth.login"


def test_fr_plt_05_only_admins_can_read_the_audit_log(client, make_user, login):
    make_user("ayse@corp.com", "employee", "hr")
    login("ayse@corp.com")

    assert client.get("/api/audit").status_code == 403
