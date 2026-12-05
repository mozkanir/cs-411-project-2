"""Performance & goal management (FR-TAL-09…12) and 360-degree anonymity (NFR-PRV-06)."""

from datetime import date, timedelta

import pytest

from app.talent.performance import service as performance


@pytest.fixture
def cycle(client, company, as_person):
    as_person(company.hr)
    response = client.post("/api/review-cycles", json={
        "name": "2026 H2", "start_date": str(date.today() - timedelta(days=60)),
        "end_date": str(date.today() + timedelta(days=30))})
    assert response.status_code == 201, response.text
    return response.json()


def my_review(client, cycle_id):
    return client.get("/api/reviews", params={"cycle_id": cycle_id}).json()[0]


def test_fr_tal_09_hr_opens_a_cycle_with_a_review_for_everyone(client, company, cycle, as_person):
    assert cycle["reviews"] == 3 and cycle["status"] == "open"  # Lena, Deniz, Omer
    assert client.post("/api/review-cycles", json={"name": "2026 h2", "start_date": "2026-07-01",
                                                   "end_date": "2026-12-31"}).status_code == 409
    as_person(company.lead)
    assert client.post("/api/review-cycles", json={"name": "X cycle", "start_date": "2026-07-01",
                                                   "end_date": "2026-12-31"}).status_code == 403


def test_fr_tal_09_weighted_okr_and_kpi_goals(client, company, cycle, as_person):
    as_person(company.dev)
    kpi = client.post("/api/goals", json={"cycle_id": cycle["id"], "title": "Close support tickets", "kind": "kpi",
                                          "weight": 1, "target_value": 40, "unit": "tickets"})
    assert kpi.status_code == 201, kpi.text
    okr = client.post("/api/goals", json={
        "cycle_id": cycle["id"], "title": "Make the API faster", "kind": "okr", "weight": 3,
        "key_results": [{"title": "p95 latency under 200 ms", "target": 1}, {"title": "Cache 5 endpoints", "target": 5}]})
    assert okr.status_code == 201
    assert client.post("/api/goals", json={"cycle_id": cycle["id"], "title": "No key results", "kind": "okr"}).status_code == 422

    assert client.patch(f"/api/goals/{kpi.json()['id']}", json={"current_value": 50}).json()["progress"] == 100  # capped
    kr = okr.json()["key_results"][1]
    assert client.patch(f"/api/key-results/{kr['id']}", json={"current": 4}).json()["progress"] == 40  # (0 + 0.8) / 2
    # Weighted: (1 × 100 % + 3 × 40 %) / 4 = 55 %
    assert my_review(client, cycle["id"])["goal_progress"] == 55

    as_person(company.lead)  # the manager can set goals for a direct report
    added = client.post("/api/goals", json={"cycle_id": cycle["id"], "employee_id": company.dev.employee_id,
                                            "title": "Mentor the intern", "kind": "kpi", "target_value": 10})
    assert added.status_code == 201 and added.json()["created_by_name"] == "Lena"
    assert len(client.get("/api/goals", params={"cycle_id": cycle["id"], "employee_id": company.dev.employee_id}).json()) == 3

    as_person(company.other)  # a colleague cannot
    assert client.get("/api/goals", params={"cycle_id": cycle["id"], "employee_id": company.dev.employee_id}).status_code == 403

    as_person(company.hr)
    client.post(f"/api/review-cycles/{cycle['id']}/close")
    as_person(company.dev)  # goals are locked after the cycle closes
    assert client.patch(f"/api/goals/{kpi.json()['id']}", json={"current_value": 1}).status_code == 409
    assert not client.get("/api/goals", params={"cycle_id": cycle["id"]}).json()[0]["can_edit"]


def test_fr_tal_10_self_and_manager_appraisal(client, company, cycle, as_person, db):
    as_person(company.dev)
    review = my_review(client, cycle["id"])
    assert review["status"] == "self_assessment" and review["can_self_assess"]
    assert client.post(f"/api/reviews/{review['id']}/manager", json={"rating": 5}).status_code == 403
    done = client.post(f"/api/reviews/{review['id']}/self", json={"rating": 4, "comment": "Shipped the payments API"})
    assert done.json()["status"] == "manager_assessment"
    assert client.post(f"/api/reviews/{review['id']}/self", json={"rating": 5}).status_code == 409

    as_person(company.lead)
    team = client.get("/api/reviews", params={"cycle_id": cycle["id"], "scope": "team"}).json()
    assert [r["employee_name"] for r in team] == ["Deniz Test"] and team[0]["self_rating"] == 4
    completed = client.post(f"/api/reviews/{review['id']}/manager", json={"rating": 3, "comment": "Solid year"})
    assert completed.json()["status"] == "completed"

    as_person(company.dev)
    mine = my_review(client, cycle["id"])
    assert (mine["manager_rating"], mine["manager_name"]) == (3, "Lena")
    assert any(n["title"] == "Your performance review is completed"
               for n in client.get("/api/notifications").json()["items"])
    assert performance.latest_ratings(db) == {company.dev.employee_id: 3}

    as_person(company.other)
    assert client.get(f"/api/reviews/{review['id']}").status_code == 403
    assert client.get("/api/reviews", params={"cycle_id": cycle["id"], "scope": "all"}).status_code == 403


def test_fr_tal_10_employee_sees_the_manager_rating_only_when_completed(client, company, cycle, as_person, db):
    as_person(company.dev)
    review = my_review(client, cycle["id"])
    # The manager drafts nothing visible: the rating is saved only with completion. Simulate a
    # half-done state in the database to prove the API hides it.
    from sqlalchemy import text
    db.execute(text("UPDATE reviews SET manager_rating = 2, manager_comment = 'draft' WHERE id = :i"), {"i": review["id"]})
    db.commit()
    hidden = client.get(f"/api/reviews/{review['id']}").json()
    assert hidden["manager_rating"] is None and hidden["manager_comment"] is None


def test_fr_tal_11_and_nfr_prv_06_360_feedback_is_aggregated_and_anonymous(client, company, cycle, as_person,
                                                                           login):
    as_person(company.hr)  # one more colleague, so that four people can answer
    pia = client.post("/api/employees", json={"first_name": "Pia", "last_name": "Peer", "email": "pia@company.com",
                                              "position_id": company.dev_position,
                                              "hire_date": str(date.today() - timedelta(days=100))}).json()

    as_person(company.dev)
    review = my_review(client, cycle["id"])
    found = client.get("/api/performance/colleagues", params={"q": "omer"}).json()
    assert [c["full_name"] for c in found] == ["Omer Test"]
    response = client.post(f"/api/reviews/{review['id']}/feedback-requests", json={
        "reviewer_ids": [company.other.employee_id, company.lead.employee_id, pia["employee"]["id"]]})
    assert response.status_code == 200 and response.json()["feedback_requested"] == 3
    assert client.post(f"/api/reviews/{review['id']}/feedback-requests",
                       json={"reviewer_ids": [company.dev.employee_id]}).status_code == 422

    def answer(person_login, rating, strengths):
        person_login()
        task = client.get("/api/feedback-requests/mine").json()[0]
        assert task["reviewee_name"] == "Deniz Test"
        assert client.post(f"/api/feedback-requests/{task['id']}/answer",
                           json={"rating": rating, "strengths": strengths}).status_code == 204
        return task

    lead_task = answer(lambda: as_person(company.lead), 5, "Great ownership")
    assert lead_task["relationship"] == "manager"
    answer(lambda: as_person(company.other), 3, "Helpful in code reviews")

    as_person(company.dev)  # two answers: below the threshold of three
    results = client.get(f"/api/reviews/{review['id']}/feedback").json()
    assert results["answered"] == 2 and not results["visible"]
    assert results["average_rating"] is None and results["strengths"] == []
    assert sorted(results["reviewers_asked"]) == ["Lena", "Omer Test", "Pia Peer"]  # who was asked, not who answered

    answer(lambda: login("pia@company.com", pia["temporary_password"]), 4, "Explains things clearly")
    as_person(company.dev)
    results = client.get(f"/api/reviews/{review['id']}/feedback").json()
    assert results["visible"] and results["average_rating"] == 4.0
    assert sorted(results["strengths"]) == ["Explains things clearly", "Great ownership", "Helpful in code reviews"]
    assert results["groups"] == []  # 2 peers and 1 manager: no group reaches three, so none is shown alone
    answers_only = str({k: v for k, v in results.items() if k != "reviewers_asked"})
    assert not any(name in answers_only for name in ("Lena", "Omer", "Pia"))  # no names next to the answers

    as_person(company.lead)  # the manager sees the same aggregate; a colleague does not
    assert client.get(f"/api/reviews/{review['id']}/feedback").json()["visible"]
    as_person(company.other)
    assert client.get(f"/api/reviews/{review['id']}/feedback").status_code == 403
    assert client.post(f"/api/feedback-requests/{lead_task['id']}/answer", json={"rating": 1}).status_code == 404


def test_fr_tal_12_continuous_feedback(client, company, as_person):
    as_person(company.other)
    given = client.post("/api/feedback-notes", json={"employee_id": company.dev.employee_id, "kind": "recognition",
                                                     "text": "Thanks for fixing the release at midnight!"})
    assert given.status_code == 201 and given.json()["from_name"] == "Omer Test"
    assert client.post("/api/feedback-notes", json={"employee_id": company.other.employee_id, "kind": "recognition",
                                                    "text": "I am great"}).status_code == 422
    assert [n["to_name"] for n in client.get("/api/feedback-notes", params={"given": True}).json()] == ["Deniz Test"]
    assert client.get("/api/feedback-notes", params={"employee_id": company.dev.employee_id}).status_code == 403

    as_person(company.lead)
    client.post("/api/feedback-notes", json={"employee_id": company.dev.employee_id, "kind": "development",
                                             "text": "Write the design doc before coding next time."})
    assert len(client.get("/api/feedback-notes", params={"employee_id": company.dev.employee_id}).json()) == 2

    as_person(company.dev)
    received = client.get("/api/feedback-notes").json()
    assert {n["kind"] for n in received} == {"recognition", "development"}
    assert any(n["title"] == "You received recognition" for n in client.get("/api/notifications").json()["items"])
