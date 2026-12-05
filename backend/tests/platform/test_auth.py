"""Authentication: FR-PLT-01, FR-PLT-02, FR-PLT-03, NFR-SEC-01, NFR-SEC-03, NFR-SEC-04."""

from app.platform.auth.dependencies import SESSION_COOKIE
from app.platform.security import create_access_token
from app.platform.users import repository as users


def test_fr_plt_01_user_logs_in_with_email_and_password(client, make_user):
    make_user("ayse@corp.com", "employee")

    response = client.post("/api/auth/login", json={"email": "Ayse@Corp.com ", "password": "password123"})

    assert response.status_code == 200
    assert response.json()["email"] == "ayse@corp.com"
    assert client.get("/api/auth/me").status_code == 200


def test_fr_plt_01_wrong_password_is_rejected_with_generic_message(client, make_user):
    make_user("ayse@corp.com")

    wrong_password = client.post("/api/auth/login", json={"email": "ayse@corp.com", "password": "nope-nope"})
    unknown_email = client.post("/api/auth/login", json={"email": "who@corp.com", "password": "nope-nope"})

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()  # does not reveal which part was wrong


def test_fr_plt_01_inactive_user_cannot_log_in(client, make_user):
    make_user("left@corp.com", active=False)

    response = client.post("/api/auth/login", json={"email": "left@corp.com", "password": "password123"})

    assert response.status_code == 401


def test_fr_plt_01_logout_ends_the_session(client, make_user, login):
    make_user("ayse@corp.com")
    login("ayse@corp.com")

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_fr_plt_01_candidate_registers_own_account(client):
    response = client.post(
        "/api/auth/register",
        json={"email": "cand@mail.com", "full_name": "Can Didate", "password": "password123"},
    )

    assert response.status_code == 201
    assert response.json()["roles"] == ["candidate"]
    assert client.get("/api/auth/me").json()["email"] == "cand@mail.com"  # signed in right away


def test_fr_plt_01_registration_with_existing_email_is_rejected(client, make_user):
    make_user("taken@mail.com")

    response = client.post(
        "/api/auth/register", json={"email": "taken@mail.com", "full_name": "X", "password": "password123"}
    )

    assert response.status_code == 409


def test_fr_plt_02_current_user_endpoint_returns_roles_for_the_menu(client, make_user, login):
    make_user("lead@corp.com", "employee", "manager")
    login("lead@corp.com")

    assert client.get("/api/auth/me").json()["roles"] == ["employee", "manager"]


def test_fr_plt_03_user_changes_own_password(client, make_user, login):
    make_user("ayse@corp.com")
    login("ayse@corp.com")

    wrong = client.post("/api/auth/change-password",
                        json={"current_password": "wrong-one", "new_password": "newpassword1"})
    ok = client.post("/api/auth/change-password",
                     json={"current_password": "password123", "new_password": "newpassword1"})

    assert wrong.status_code == 422
    assert ok.status_code == 204
    login("ayse@corp.com", "newpassword1")


def test_fr_plt_03_new_password_must_be_at_least_8_characters(client, make_user, login):
    make_user("ayse@corp.com")
    login("ayse@corp.com")

    response = client.post("/api/auth/change-password",
                           json={"current_password": "password123", "new_password": "short"})

    assert response.status_code == 422


def test_nfr_sec_01_passwords_are_stored_only_as_bcrypt_hashes(client, db):
    client.post("/api/auth/register",
                json={"email": "cand@mail.com", "full_name": "C", "password": "password123"})

    stored = users.get_by_email(db, "cand@mail.com").password_hash

    assert "password123" not in stored
    assert stored.startswith("$2b$")


def test_nfr_sec_03_expired_session_token_is_rejected(client, make_user, settings):
    user = make_user("ayse@corp.com")
    expired = create_access_token(user.id, settings.security.secret_key, expires_minutes=-1)
    client.cookies.set(SESSION_COOKIE, expired)

    assert client.get("/api/auth/me").status_code == 401


def test_nfr_sec_03_session_token_expires_after_60_minutes(client, make_user):
    make_user("ayse@corp.com")

    response = client.post("/api/auth/login", json={"email": "ayse@corp.com", "password": "password123"})

    assert "Max-Age=3600" in response.headers["set-cookie"]


def test_nfr_sec_03_tampered_token_is_rejected(client, make_user):
    user = make_user("ayse@corp.com")
    forged = create_access_token(user.id, "another-secret-key-of-at-least-32-bytes!!", expires_minutes=60)
    client.cookies.set(SESSION_COOKIE, forged)

    assert client.get("/api/auth/me").status_code == 401


def test_nfr_sec_04_session_cookie_is_http_only_and_same_site(client, make_user):
    make_user("ayse@corp.com")

    response = client.post("/api/auth/login", json={"email": "ayse@corp.com", "password": "password123"})
    cookie = response.headers["set-cookie"]

    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert SESSION_COOKIE not in response.text  # the token is never exposed to JavaScript
