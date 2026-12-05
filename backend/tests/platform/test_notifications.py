"""In-app notifications: FR-PLT-06."""


def my_notifications(client, **params):
    return client.get("/api/notifications", params=params).json()


def test_fr_plt_06_new_user_receives_a_welcome_notification(client, as_admin, login):
    client.post("/api/users", json={"email": "new@corp.com", "full_name": "New", "password": "password123",
                                    "roles": ["employee"]})
    login("new@corp.com")

    page = my_notifications(client)

    assert page["unread"] == 1
    assert page["items"][0]["title"] == "Welcome aboard"


def test_fr_plt_06_user_is_notified_when_password_is_reset(client, as_admin, make_user, login):
    user = make_user("ayse@corp.com")
    client.post(f"/api/users/{user.id}/reset-password", json={"new_password": "temporary99"})
    login("ayse@corp.com", "temporary99")

    assert my_notifications(client)["items"][0]["title"] == "Your password was reset"


def test_fr_plt_06_user_marks_notifications_as_read(client, make_user, login):
    client.post("/api/auth/register", json={"email": "c@mail.com", "full_name": "C", "password": "password123"})
    notification_id = my_notifications(client)["items"][0]["id"]

    response = client.post(f"/api/notifications/{notification_id}/read")

    assert response.json()["is_read"] is True
    assert my_notifications(client)["unread"] == 0
    assert my_notifications(client, unread_only=True)["items"] == []


def test_fr_plt_06_user_marks_all_notifications_as_read(client, as_admin, make_user, login):
    user = make_user("ayse@corp.com")
    for _ in range(3):
        client.post(f"/api/users/{user.id}/reset-password", json={"new_password": "temporary99"})
    login("ayse@corp.com", "temporary99")

    client.post("/api/notifications/read-all")

    assert my_notifications(client)["unread"] == 0


def test_fr_plt_06_users_cannot_read_each_others_notifications(client, make_user, login):
    client.post("/api/auth/register", json={"email": "c@mail.com", "full_name": "C", "password": "password123"})
    others_id = my_notifications(client)["items"][0]["id"]
    make_user("ayse@corp.com")
    login("ayse@corp.com")

    assert client.post(f"/api/notifications/{others_id}/read").status_code == 404
