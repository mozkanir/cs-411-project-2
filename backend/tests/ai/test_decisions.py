"""Decision support (FR-AI-15…18) and its privacy rules (NFR-PRV-09, NFR-PRV-13).

In the small company Lena leads Deniz; Omer reports to nobody. Developers need Python 4 and SQL 2, the lead position
Python 5 and Communication 3. Deniz has Python 3, SQL 2 and Communication 3, Omer Python 5, SQL 2 and Communication 4.
"""

import json
from datetime import date, timedelta

import pytest

from app.ai.decisions import service
from app.ai.decisions.explanation import is_faithful, template
from app.ai.decisions.models import Recommendation, RecommendationOption
from app.ai.decisions.schemas import Explanation
from app.ai.llm.types import LLMReply
from app.analytics.attrition import service as attrition
from app.database import utcnow
from app.platform.audit.models import AuditLog
from tests.talent.conftest import apply

NAMES = ("Lena", "Deniz", "Omer", "Test", "Cem", "Aday", "Efe", "Kaplan")


@pytest.fixture
def skilled(client, company, as_person):
    as_person(company.hr)

    def levels(path, **values):
        response = client.put(path, json={"items": [{"competency_id": getattr(company, name), "level": level}
                                                    for name, level in values.items()]})
        assert response.status_code == 200, response.text

    levels(f"/api/competencies/positions/{company.lead_position}", python=5, communication=3)
    levels(f"/api/competencies/employees/{company.dev.employee_id}", python=3, sql=2, communication=3)
    levels(f"/api/competencies/employees/{company.other.employee_id}", python=5, sql=2, communication=4)
    response = client.post("/api/trainings", json={
        "title": "Advanced Python", "capacity": 5, "competencies": [{"competency_id": company.python, "level_gained": 5}]})
    assert response.status_code == 201, response.text
    return company


@pytest.fixture
def memo(client):
    def _create(context, subject_id=None, status=201):
        response = client.post("/api/recommendations", json={"context": context, "subject_id": subject_id})
        assert response.status_code == status, response.text
        return response.json()
    return _create


@pytest.fixture
def decide(client):
    def _decide(memo, decision, status=200, **body):
        response = client.post(f"/api/recommendations/{memo['id']}/decision", json={"decision": decision, **body})
        assert response.status_code == status, response.text
        return response.json()
    return _decide


@pytest.fixture
def applicants(client, company, open_posting, candidate):
    """Two applicants: Efe meets every requirement, Cem does not."""
    posting = open_posting()
    for email, name, skills in (("cem@mail.com", "Cem Aday", [(company.python, 2)]),
                                ("efe@mail.com", "Efe Kaplan", [(company.python, 4), (company.sql, 3)])):
        candidate(email, name)
        response = apply(client, posting, skills)
        assert response.status_code == 201, response.text
    return posting


def visible(client, memo) -> bool:
    single = client.get(f"/api/recommendations/{memo['id']}").status_code
    listed = memo["id"] in [r["id"] for r in client.get("/api/recommendations").json()["items"]]
    assert (single == 200) == listed
    return listed


def actions(db, memo):
    return [(a.action, a.actor_email, a.details) for a in db.query(AuditLog)
            .filter_by(entity_type="recommendation", entity_id=memo["id"]).order_by(AuditLog.id)]


# ---------- FR-AI-15: memos from existing signals ----------

def test_fr_ai_15_applicants_are_ranked_by_the_match_score_of_recruitment(client, company, applicants, as_person, memo):
    as_person(company.recruiter)
    existing = client.get("/api/applications", params={"posting_id": applicants}).json()["items"]
    found = memo("recruitment", applicants)
    assert (found["title"], found["status"]) == ("Backend Developer", "pending")
    assert [o["title"] for o in found["options"]] == [a["full_name"] for a in existing] == ["Efe Kaplan", "Cem Aday"]
    first, second = found["options"]
    assert first["factors"][0] == {"label": "Skill match", "value": "100 %", "effect": "for"}
    assert "Gap in Python" in [f["label"] for f in second["factors"]]
    assert found["summary"] and first["explanation"] and found["offline"]


def test_fr_ai_15_internal_matches_keep_the_order_of_skills_intelligence(client, skilled, as_person, memo):
    as_person(skilled.hr)
    existing = client.get(f"/api/analytics/skills/roles/{skilled.lead_position}/matches").json()["items"]
    found = memo("mobility", skilled.lead_position)
    assert [o["title"] for o in found["options"]] == [m["full_name"] for m in existing] == ["Omer Test", "Deniz Test"]
    assert found["options"][0]["factors"][0]["value"].startswith(f"{existing[0]['readiness']} %")
    assert found["options"][0]["detail"] == "Backend Developer · Engineering"


def test_fr_ai_15_a_manager_gets_options_for_the_development_of_a_report(skilled, as_person, memo):
    as_person(skilled.lead)
    found = memo("development", skilled.dev.employee_id)
    assert found["title"] == "Deniz Test"
    assert (found["options"][0]["kind"], found["options"][0]["title"]) == ("training", "Advanced Python")
    assert {"label": "Closes", "value": "Python 3 → 4", "effect": "for"} in found["options"][0]["factors"]


def test_fr_ai_15_a_team_memo_proposes_moves_into_open_roles(client, skilled, as_person, memo):
    as_person(skilled.hr)
    memo("allocation", status=422)  # HR chooses a department
    found = memo("allocation", skilled.department_id)
    assert found["options"][0]["title"] == "Move Omer Test into Engineering Lead"
    as_person(skilled.lead)
    assert "Omer" not in json.dumps(memo("allocation"))  # only people who report to Lena
    memo("allocation", skilled.department_id, status=403)


def test_fr_ai_15_contexts_offer_only_what_the_role_may_ask(client, skilled, applicants, as_person, memo):
    def offered():
        return {c["context"]: [s["id"] for s in c["subjects"]] for c in client.get("/api/recommendations/contexts").json()}

    as_person(skilled.recruiter)
    assert offered() == {"recruitment": [applicants]}
    memo("mobility", skilled.lead_position, status=403)
    memo("development", skilled.dev.employee_id, status=403)
    as_person(skilled.lead)
    assert offered()["development"] == [skilled.dev.employee_id] and "recruitment" not in offered()
    memo("recruitment", applicants, status=403)
    memo("development", skilled.other.employee_id, status=403)  # not a direct report
    memo("development", skilled.lead.employee_id, status=403)   # not about oneself
    memo("development", status=422)
    as_person(skilled.hr)
    assert set(offered()) == {"recruitment", "mobility", "development", "allocation"}
    as_person(skilled.dev)
    assert client.get("/api/recommendations/contexts").status_code == 403


def test_fr_ai_15_a_report_who_starts_later_is_not_offered(client, skilled, as_person):
    as_person(skilled.hr)
    hired = client.post("/api/employees", json={
        "first_name": "Nil", "last_name": "Test", "email": "nil@company.com", "position_id": skilled.dev_position,
        "manager_id": skilled.lead.employee_id, "hire_date": str(date.today() + timedelta(days=30))})
    assert hired.status_code == 201, hired.text
    as_person(skilled.lead)
    contexts = {c["context"]: c["subjects"] for c in client.get("/api/recommendations/contexts").json()}
    assert [s["id"] for s in contexts["development"]] == [skilled.dev.employee_id]


def test_fr_ai_15_a_new_memo_replaces_the_undecided_one_only(client, skilled, as_person, memo, decide):
    as_person(skilled.hr)
    decided = memo("mobility", skilled.lead_position)
    decide(decided, "accepted")
    old = memo("mobility", skilled.lead_position)
    new = memo("mobility", skilled.lead_position)
    ids = [r["id"] for r in client.get("/api/recommendations").json()["items"]]
    assert ids == [new["id"], decided["id"]] and old["id"] not in ids


# ---------- FR-AI-16, NFR-PRV-13: the explanation ----------

def test_nfr_prv_13_only_pseudonyms_and_factors_reach_the_model(client, db, skilled, applicants, as_person, model, memo):
    as_person(skilled.hr)
    personal = {"birth_date": "1991-05-17", "address": "Rose Street 5"}
    assert client.patch(f"/api/employees/{skilled.dev.employee_id}", json=personal).status_code == 200

    answer = json.dumps({"summary": "Person A is first.", "points": []})
    for context, subject in (("recruitment", applicants), ("mobility", skilled.lead_position),
                             ("development", skilled.dev.employee_id), ("allocation", skilled.department_id)):
        model.says(answer)
        memo(context, subject)
    assert len(model.payloads) == 4 and "Person A" in model.sent and "Person B" in model.sent
    # The instructions say what must not be guessed, so only the data is searched.
    data = " ".join(json.loads(p)["messages"][-1]["content"] for p in model.payloads)
    for word in (*NAMES, *personal.values(), "mail.com", "company.com", "I would love to join", "EMP", "birth",
                 "gender", "salary", "attrition", "risk"):
        assert word not in data, word


def test_nfr_prv_13_no_name_is_stored_with_a_memo(db, skilled, applicants, as_person, model, memo):
    as_person(skilled.hr)
    for context, subject in (("recruitment", applicants), ("mobility", skilled.lead_position)):
        model.says(json.dumps({"summary": "Person A is first, then Person B.", "points": []}))
        found = memo(context, subject)
        assert "Person" not in found["summary"] and found["options"][0]["title"] in found["summary"]
    stored = [v for r in db.query(Recommendation) for v in (r.subject_title, r.facts, r.explanation)]
    stored += [v for o in db.query(RecommendationOption) for v in (o.title, o.factors)]
    assert not [n for n in NAMES if n in " ".join(filter(None, stored))]


def test_fr_ai_16_the_model_explains_but_cannot_change_the_order(skilled, as_person, model, memo):
    as_person(skilled.hr)
    model.says(json.dumps({"summary": "Person A meets every requirement; Person B has a gap in Python.",
                           "points": [{"option": 2, "text": "Person B would need Python."}]}))
    found = memo("mobility", skilled.lead_position)
    assert found["summary"] == "Omer Test meets every requirement; Deniz Test has a gap in Python."
    assert not found["offline"] and [o["title"] for o in found["options"]] == ["Omer Test", "Deniz Test"]
    assert found["options"][1]["explanation"] == "Deniz Test would need Python."
    assert found["options"][0]["explanation"].startswith("In favour")  # what the model left out


@pytest.mark.parametrize("summary", [
    "Person A has 12 years of experience.",     # a number that was not given
    "Person Z is the better choice.",           # a person who is not in the memo
    "Person A is first because she is strong.",  # a guess about a protected attribute
])
def test_fr_ai_16_an_unfaithful_explanation_is_replaced_by_the_template(skilled, as_person, model, memo, summary):
    as_person(skilled.hr)
    model.says(json.dumps({"summary": summary, "points": []}))
    found = memo("mobility", skilled.lead_position)
    assert found["offline"] and found["summary"].startswith("First option: Omer Test.")


def test_fr_ai_16_the_template_passes_its_own_check():
    given = {"question": "Who?", "subject": "Lead", "order_is_based_on": "Readiness.", "facts": [], "options": [
        {"option": 1, "title": "Person A", "factors": [{"label": "Skill match", "value": "87.5 %", "effect": "for"}]},
        {"option": 2, "title": "Person B", "factors": []}]}
    written = template(given)
    assert is_faithful(written, given) and "87.5 %" in written.points[0].text
    assert not is_faithful(Explanation(summary="Fine", points=[{"option": 3, "text": "x"}]), given)


def test_nfr_rel_05_a_failing_model_does_not_stop_a_memo(skilled, as_person, model, memo):
    as_person(skilled.hr)
    model.replies += [LLMReply(text="not JSON"), LLMReply(text="still not JSON")]  # both models
    found = memo("mobility", skilled.lead_position)
    assert found["offline"] and len(model.payloads) == 2 and found["options"][0]["explanation"]


# ---------- FR-AI-17: decisions ----------

def test_fr_ai_17_accepting_is_audited_and_changes_nothing_else(client, db, skilled, applicants, as_person, memo, decide):
    as_person(skilled.recruiter)
    found = memo("recruitment", applicants)
    before = client.get("/api/applications", params={"posting_id": applicants}).json()
    assert found["next_step"] is None
    done = decide(found, "accepted")
    assert (done["status"], done["chosen_rank"]) == ("accepted", 1)
    assert done["decided_by_name"] and done["decided_at"]
    assert done["next_step"] == {"label": "Open the application",
                                 "href": f"/application.html?id={before['items'][0]['id']}"}
    assert client.get("/api/applications", params={"posting_id": applicants}).json() == before
    assert actions(db, found) == [
        ("recommendation.created", skilled.recruiter.email, "recruitment, 2 options"),
        ("recommendation.accepted", skilled.recruiter.email, "recruitment, option 1")]
    decide(found, "rejected", status=409, reason="Changed my mind")


def test_fr_ai_17_not_following_needs_a_reason_that_stays_out_of_the_audit_log(db, skilled, as_person, memo, decide):
    as_person(skilled.hr)
    found = memo("mobility", skilled.lead_position)
    decide(found, "rejected", status=422)
    decide(found, "overridden", status=422, option=2, reason="  ")
    decide(found, "overridden", status=422, option=1, reason="It is the first")
    decide(found, "overridden", status=422, option=9, reason="Unknown")
    decide(found, "accepted", status=422, option=2)
    decide(found, "rejected", status=422, option=2, reason="Nobody")
    done = decide(found, "overridden", option=2, reason="Deniz wants to lead a team")
    assert (done["status"], done["chosen_rank"], done["reason"]) == ("overridden", 2, "Deniz wants to lead a team")
    assert done["next_step"]["href"].endswith(f"position={skilled.lead_position}&person={skilled.dev.employee_id}")
    assert actions(db, found)[-1] == ("recommendation.overridden", skilled.hr.email, "mobility, option 2")

    other = memo("mobility", skilled.lead_position)
    done = decide(other, "overridden", reason="We hire from outside")  # something that is not in the memo
    assert (done["status"], done["chosen_rank"], done["next_step"]) == ("overridden", None, None)


def test_fr_ai_17_viewing_is_audited_and_old_memos_are_deleted(client, db, settings, skilled, as_person, memo):
    as_person(skilled.hr)
    found = memo("mobility", skilled.lead_position)
    client.get(f"/api/recommendations/{found['id']}")
    assert actions(db, found)[-1][0] == "recommendation.viewed"
    assert service.delete_expired(db, settings) == 0
    db.query(Recommendation).one().created_at = utcnow().replace(year=2020)
    db.commit()
    assert service.delete_expired(db, settings) == 1
    assert db.query(RecommendationOption).count() == 0


# ---------- Who sees what (NFR-PRV-13, NFR-PRV-09) ----------

def test_nfr_prv_13_memos_are_visible_by_role_and_never_to_the_people_in_them(client, db, skilled, applicants, as_person,
                                                                             memo, login):
    as_person(skilled.recruiter)
    recruitment = memo("recruitment", applicants)
    as_person(skilled.hr)
    mobility, development = memo("mobility", skilled.lead_position), memo("development", skilled.dev.employee_id)
    assert all(visible(client, m) for m in (recruitment, mobility, development))
    as_person(skilled.recruiter)
    assert [visible(client, m) for m in (recruitment, mobility, development)] == [True, False, False]
    as_person(skilled.lead)  # Deniz reports to Lena; the mobility memo also names Omer
    assert [visible(client, m) for m in (recruitment, mobility, development)] == [False, False, True]

    from app.platform.users.models import User
    db.get(User, skilled.dev.user_id).set_roles(["employee", "hr"])  # even HR does not see a memo about themselves
    db.get(User, skilled.other.user_id).set_roles(["employee", "manager"])
    db.commit()
    as_person(skilled.dev)
    assert [visible(client, m) for m in (recruitment, mobility, development)] == [True, False, False]
    assert client.post(f"/api/recommendations/{development['id']}/decision",
                       json={"decision": "accepted"}).status_code == 404
    as_person(skilled.other)
    assert not any(visible(client, m) for m in (recruitment, mobility, development))
    login("admin@hrm.local", "admin12345")
    assert client.get("/api/recommendations").status_code == 403


def test_nfr_prv_13_a_manager_loses_access_when_the_person_leaves_the_team(client, skilled, as_person, memo):
    as_person(skilled.lead)
    found = memo("development", skilled.dev.employee_id)
    assert visible(client, found)
    as_person(skilled.hr)
    assert client.patch(f"/api/employees/{skilled.dev.employee_id}",
                        json={"manager_id": skilled.other.employee_id}).status_code == 200
    as_person(skilled.lead)
    assert not visible(client, found)


def test_nfr_prv_13_a_recruiter_who_applied_gets_no_memo_about_the_job(client, db, company, open_posting, as_person, memo):
    from app.platform.users.models import User

    posting = open_posting()
    db.get(User, company.lead.user_id).set_roles(["employee", "recruiter"])
    db.commit()
    as_person(company.lead)
    assert client.post(f"/api/postings/{posting}/apply", json={}).status_code == 201
    memo("recruitment", posting, status=403)


def test_nfr_prv_09_attrition_risk_is_shown_live_and_never_stored_or_sent(client, db, skilled, applicants, as_person,
                                                                         model, memo, monkeypatch):
    levels = {skilled.dev.employee_id: "high", skilled.other.employee_id: "medium"}
    monkeypatch.setattr(attrition, "current_levels", lambda _db: dict(levels))
    model.replies += [LLMReply(text=json.dumps({"summary": "See the factors.", "points": []})) for _ in range(3)]
    as_person(skilled.hr)
    mobility = memo("mobility", skilled.lead_position)
    assert {o["title"]: o["risk"] for o in mobility["options"]} == {"Omer Test": "medium", "Deniz Test": "high"}
    as_person(skilled.lead)
    development = memo("development", skilled.dev.employee_id)
    assert development["risk"] == "high"
    as_person(skilled.recruiter)
    assert all(o["risk"] is None for o in memo("recruitment", applicants)["options"])

    stored = [v for r in db.query(Recommendation) for v in (r.facts, r.explanation)]
    stored += [o.factors for o in db.query(RecommendationOption)]
    sent = [json.loads(p)["messages"][-1]["content"] for p in model.payloads]
    assert not [t for t in stored + sent if '"high"' in t or '"medium"' in t or "risk" in t.lower()]
    levels[skilled.dev.employee_id] = "low"
    as_person(skilled.lead)
    assert client.get(f"/api/recommendations/{development['id']}").json()["risk"] == "low"


# ---------- FR-AI-18: oversight ----------

def test_fr_ai_18_oversight_counts_decisions_per_context(client, skilled, as_person, make_user, login, memo, decide):
    as_person(skilled.hr)
    decide(memo("mobility", skilled.lead_position), "accepted")
    decide(memo("mobility", skilled.lead_position), "overridden", reason="We hire")
    decide(memo("mobility", skilled.lead_position), "accepted")
    decide(memo("development", skilled.dev.employee_id), "rejected", reason="Not now")
    memo("development", skilled.dev.employee_id)
    make_user("ceo@hrm.local", "executive")
    for sign_in in (lambda: as_person(skilled.hr), lambda: login("ceo@hrm.local")):
        sign_in()
        report = client.get("/api/recommendations/oversight").json()
        rows = {r["context"]: r for r in report["rows"]}
        assert {k: rows["mobility"][k] for k in ("total", "accepted", "overridden", "rejected", "pending")} \
            == {"total": 3, "accepted": 2, "overridden": 1, "rejected": 0, "pending": 0}
        assert rows["mobility"]["acceptance_rate"] == 66.7 and rows["recruitment"]["acceptance_rate"] is None
        assert (rows["development"]["rejected"], rows["development"]["pending"]) == (1, 1)
        assert report["total"]["total"] == 5 and report["written_by_model"] == 0
        assert not [n for n in NAMES if n in json.dumps(report)]
    assert client.get("/api/recommendations").status_code == 403  # executives see counts, not memos
    for person in (skilled.lead, skilled.recruiter, skilled.dev):
        as_person(person)
        assert client.get("/api/recommendations/oversight").status_code == 403
