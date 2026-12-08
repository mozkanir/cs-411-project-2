"""Surveys, sentiment, recognition programs and the engagement dashboard (FR-AI-19…24, NFR-PRV-14).

Engineering has six people who all report to Lena. Sales has seven people; its sub-department Legal has two and is
therefore joined with Sales (k = 5), which makes a group of nine.
"""

import json
from collections import Counter
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.ai.engagement import groups as gr
from app.ai.engagement import sentiment
from app.ai.engagement.models import Survey, SurveyAnswer, SurveyParticipation, SurveyResponse
from app.ai.engagement.service import engagement_by_department
from app.platform.audit.models import AuditLog
from app.platform.notifications.models import Notification
from tests.talent.conftest import Person

TODAY, NEXT_WEEK = date.today(), date.today() + timedelta(days=7)
QUESTIONS = [{"kind": "likert", "text": "I enjoy my work"}, {"kind": "likert", "text": "My work is recognised"},
             {"kind": "enps", "text": "Would you recommend us as an employer?"},
             {"kind": "text", "text": "What should we change?"}]


@pytest.fixture
def staff(client, company, as_person):
    as_person(company.hr)

    def post(path, **body):
        response = client.post(path, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def hire(first, position, manager_id=None):
        created = post("/api/employees", first_name=first, last_name="Test", email=f"{first.lower()}@company.com",
                       position_id=position, manager_id=manager_id, hire_date=str(TODAY - timedelta(days=100)))
        return Person(f"{first.lower()}@company.com", created["temporary_password"], created["employee"]["user_id"],
                      created["employee"]["id"])

    lena = company.lead.employee_id
    assert client.patch(f"/api/employees/{company.other.employee_id}", json={"manager_id": lena}).status_code == 200
    assert client.patch(f"/api/positions/{company.dev_position}", json={"planned_headcount": 10}).status_code == 200
    sales = post("/api/departments", name="Sales", code="SAL")["id"]
    legal = post("/api/departments", name="Legal", code="LEG", parent_id=sales)["id"]
    seller = post("/api/positions", title="Seller", department_id=sales, planned_headcount=9)["id"]
    lawyer = post("/api/positions", title="Lawyer", department_id=legal, planned_headcount=3)["id"]
    return SimpleNamespace(
        engineering=[company.lead, company.dev, company.other, *[hire(f"Eng{i}", company.dev_position, lena) for i in "abc"]],
        sales=[hire(f"Sel{i}", seller) for i in "abcdefg"], legal=[hire(f"Law{i}", lawyer) for i in "ab"],
        sales_id=sales, legal_id=legal, engineering_id=company.department_id)


@pytest.fixture
def new_survey(client, company, as_person):
    def _create(publish=True, **changes):
        as_person(company.hr)
        response = client.post("/api/surveys", json={"title": "Pulse", "ends_on": str(NEXT_WEEK), "questions": QUESTIONS}
                               | changes)
        assert response.status_code == 201, response.text
        survey = response.json()
        if publish:
            response = client.post(f"/api/surveys/{survey['id']}/publish")
            assert response.status_code == 200, response.text
        return response.json()
    return _create


@pytest.fixture
def answer(client, as_person):
    def _answer(person, survey, likert=4, enps=9, text=None, status=204):
        as_person(person)
        first, second, score, free = [q["id"] for q in survey["questions"]]
        response = client.post(f"/api/surveys/{survey['id']}/responses", json={"answers": [
            {"question_id": first, "value": likert}, {"question_id": second, "value": likert},
            {"question_id": score, "value": enps}, {"question_id": free, "text": text}]})
        assert response.status_code == status, response.text
        return response
    return _answer


@pytest.fixture
def finish(client, company, as_person):
    """HR ends the survey and analyses the texts."""
    def _finish(survey, analyse=True):
        as_person(company.hr)
        assert client.post(f"/api/surveys/{survey['id']}/close").status_code == 200
        if analyse:
            response = client.post(f"/api/surveys/{survey['id']}/analyse")
            assert response.status_code == 200, response.text
            return response.json()
    return _finish


def results(client, survey):
    response = client.get(f"/api/surveys/{survey['id']}/results")
    assert response.status_code == 200, response.text
    data = response.json()
    return data, {d["name"]: d for d in data["departments"]}


# ---------- FR-AI-19: surveys ----------

def test_fr_ai_19_hr_prepares_publishes_and_ends_a_survey(client, db, company, staff, as_person, new_survey):
    draft = new_survey(publish=False)
    url = f"/api/surveys/{draft['id']}"
    body = {"title": "Pulse 2", "ends_on": str(NEXT_WEEK), "questions": QUESTIONS[:3]}
    assert draft["status"] == "draft" and client.put(url, json=body).json()["title"] == "Pulse 2"
    assert client.get("/api/surveys/mine").json() == []
    assert client.get(f"{url}/results").status_code == 409
    published = client.post(f"{url}/publish").json()
    assert (published["status"], published["invited"], published["responses"]) == ("open", 15, 0)
    for response in (client.put(url, json=body), client.delete(url), client.post(f"{url}/publish")):
        assert response.status_code == 409
    told = db.query(Notification).filter_by(title="Your opinion counts").all()
    assert {n.user_id for n in told} == {p.user_id for p in staff.engineering + staff.sales + staff.legal}
    assert client.post(f"{url}/close").json()["status"] == "closed"
    assert client.post(f"{url}/close").status_code == 409
    for person in (company.lead, company.dev, company.recruiter):
        as_person(person)
        assert client.get("/api/surveys").status_code == client.post("/api/surveys", json=body).status_code == 403


@pytest.mark.parametrize("change", [
    {"questions": []}, {"questions": [{"kind": "text", "text": "Only words"}]}, {"questions": [QUESTIONS[2]] * 2},
    {"questions": [{"kind": "yesno", "text": "Really?"}]}, {"ends_on": "2020-01-01"}, {"title": " "}])
def test_fr_ai_19_invalid_surveys_are_refused(client, company, as_person, change):
    as_person(company.hr)
    body = {"title": "Pulse", "ends_on": str(NEXT_WEEK), "questions": QUESTIONS} | change
    assert client.post("/api/surveys", json=body).status_code == 422


def test_fr_ai_19_a_survey_reaches_its_audience_only(client, staff, as_person, new_survey, answer):
    survey = new_survey(department_ids=[staff.sales_id])
    assert survey["invited"] == 9  # with the sub-department
    as_person(staff.legal[0])
    assert [s["id"] for s in client.get("/api/surveys/mine").json()] == [survey["id"]]
    as_person(staff.engineering[1])
    assert client.get("/api/surveys/mine").json() == []
    answer(staff.engineering[1], survey, status=404)


def test_nfr_prv_14_a_survey_for_too_few_people_cannot_be_published(client, staff, new_survey):
    draft = new_survey(publish=False, department_ids=[staff.legal_id])
    response = client.post(f"/api/surveys/{draft['id']}/publish")
    assert response.status_code == 422 and "at least 5" in response.json()["detail"]


# ---------- FR-AI-20: anonymous answers ----------

def test_fr_ai_20_everyone_answers_once_while_the_survey_is_open(client, staff, as_person, new_survey, answer, finish):
    survey, person = new_survey(), staff.engineering[1]
    answer(person, survey)
    answer(person, survey, status=409)
    assert client.get("/api/surveys/mine").json()[0]["answered"] is True
    answer(staff.sales[0], survey, likert=6, status=422)
    answer(staff.sales[0], survey, enps=None, status=422)
    answer(staff.sales[0], survey)  # a refused answer does not count as participation
    finish(survey)
    answer(staff.sales[1], survey, status=409)


def test_nfr_prv_14_nothing_links_a_response_to_a_person(client, db, staff, new_survey, answer, finish):
    survey = new_survey()
    log_before = db.query(AuditLog).filter(AuditLog.action != "auth.login").count()
    for person in staff.engineering + staff.legal:
        answer(person, survey)
    columns = set(SurveyResponse.__table__.columns.keys()) | set(SurveyAnswer.__table__.columns.keys())
    assert columns == {"id", "created_at", "updated_at", "survey_id", "department_id", "response_id", "question_id",
                       "value", "text", "sentiment", "topics"}
    published = db.get(Survey, survey["id"]).published_at
    responses, participations = db.query(SurveyResponse).all(), db.query(SurveyParticipation).all()
    rows = [*responses, *participations, *db.query(SurveyAnswer)]
    assert {r.created_at for r in rows} | {r.updated_at for r in rows} == {published}
    assert len(responses) == len(participations) == 8
    assert min(r.id for r in responses) > 1000  # random, so the order of ids says nothing
    assert Counter(r.department_id for r in responses) == {staff.engineering_id: 6, staff.sales_id: 2}  # not Legal
    entries = db.query(AuditLog).filter(AuditLog.action != "auth.login").all()[log_before:]
    assert not [e for e in entries if "survey" in e.action]
    finish(survey)
    assert db.query(SurveyParticipation).count() == 0 and db.query(SurveyResponse).count() == 8


def test_nfr_prv_14_not_even_an_administrator_sees_answers(client, staff, new_survey, answer, finish, login):
    survey = new_survey()
    for person in staff.engineering:
        answer(person, survey)
    finish(survey)
    login("admin@hrm.local", "admin12345")
    for path in ("/api/surveys", f"/api/surveys/{survey['id']}", f"/api/surveys/{survey['id']}/results", "/api/engagement"):
        assert client.get(path).status_code == 403
    assert client.get(f"/api/surveys/{survey['id']}/responses").status_code in (404, 405)  # they can only be sent


# ---------- NFR-PRV-14: small groups ----------

def test_nfr_prv_14_there_are_no_results_before_the_end(client, company, staff, as_person, new_survey, answer):
    survey = new_survey()
    for person in staff.engineering:
        answer(person, survey)
    as_person(company.hr)
    assert client.get(f"/api/surveys/{survey['id']}/results").status_code == 409
    assert client.get("/api/engagement").json()["latest"] is None


def test_nfr_prv_14_results_need_enough_responses(client, staff, new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering[:4]:
        answer(person, survey, text="The office is noisy")
    finish(survey)
    data, rows = results(client, survey)
    for row in (data["total"], *rows.values()):
        assert row["suppressed"] and row["responses"] is row["score"] is row["enps"] is None and not row["questions"]


def test_nfr_prv_14_a_hidden_group_cannot_be_calculated(client, staff, new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering:
        answer(person, survey, likert=5)
    for person in staff.sales[:4]:
        answer(person, survey, likert=1)
    finish(survey)
    data, rows = results(client, survey)
    assert data["total"]["responses"] == 10
    # Four answers from Sales are too few; with Engineering they could be found by subtraction.
    assert rows["Sales"]["suppressed"] and rows["Engineering"]["suppressed"] and "Legal" not in rows


@pytest.mark.parametrize("counts, shown", [
    ({1: 8, 2: 6}, {1, 2}), ({1: 8, 2: 4}, set()), ({1: 8, 2: 6, 3: 4}, {1}), ({1: 8, 2: 3, 3: 2}, {1}),
    ({1: 8, None: 2}, set()), ({1: 8, None: 9}, {1}), ({1: 4}, set()), ({}, set())])
def test_nfr_prv_14_hidden_groups_together_have_at_least_k_responses(counts, shown):
    assert gr.visible(counts, 5) == shown


def test_nfr_prv_14_stored_groups_have_at_least_k_people():
    def departments(**parents):
        return [SimpleNamespace(id=int(i[1:]), parent_id=p) for i, p in parents.items()]

    tree = departments(d1=None, d2=1, d3=1, d4=3, d5=None)
    everyone = {1, 2, 3, 4, 5}
    assert gr.build_groups(tree, everyone, {1: 4, 2: 9, 3: 1, 4: 2, 5: 6}, 5) == {1: 1, 2: 2, 3: 1, 4: 1, 5: 5}
    # One person at the top fits nowhere: the smallest group joins, so "no group" does not mean that person.
    assert gr.build_groups(tree, everyone, {1: 1, 2: 9, 3: 6, 5: 7}, 5) == {1: None, 2: 2, 3: None, 4: None, 5: 5}
    assert gr.subtree(tree, [3]) == {3, 4}


def test_nfr_prv_14_the_promised_minimum_stays(client, settings, staff, new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering[:4]:
        answer(person, survey)
    settings.ai.engagement.min_responses = 3
    finish(survey)
    assert results(client, survey)[0]["total"]["suppressed"]


# ---------- FR-AI-21: sentiment ----------

def test_fr_ai_21_texts_are_aggregated_and_deleted(client, db, staff, new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering:
        answer(person, survey, text="Too much overtime and stress")
    for person in staff.sales:
        answer(person, survey, text="I love my friendly team")
    assert finish(survey)["texts_to_analyse"] == 0
    assert {a.text for a in db.query(SurveyAnswer).populate_existing()} == {None}
    data, rows = results(client, survey)
    assert (rows["Engineering"]["negative"], rows["Sales"]["positive"]) == (100, 100)
    assert rows["Engineering"]["topics"] == [{"topic": "workload", "count": 6}]
    assert rows["Sales"]["topics"] == [{"topic": "team and culture", "count": 7}]
    assert (data["total"]["positive"], data["total"]["negative"], data["lexicon_used"]) == (53.8, 46.2, True)
    assert "overtime" not in json.dumps(data) and "friendly" not in json.dumps(data)


def test_fr_ai_21_topics_and_moods_of_few_texts_are_hidden(client, staff, new_survey, answer, finish):
    survey = new_survey()
    for i, person in enumerate(staff.engineering + staff.sales):
        answer(person, survey, text="The salary is unfair" if i < 3 else None)
    finish(survey)
    data, rows = results(client, survey)
    assert data["total"]["score"] is not None and rows["Engineering"]["score"] is not None
    for row in (data["total"], rows["Engineering"]):
        assert row["negative"] is None and row["topics"] == []


def test_fr_ai_21_there_is_no_sentiment_until_all_texts_are_analysed(client, settings, staff, new_survey, answer, finish):
    settings.ai.engagement.analysis_batch = 1  # five texts per request
    survey = new_survey()
    for person in staff.engineering + staff.sales[:5]:
        answer(person, survey, text="I love it")
    assert finish(survey)["texts_to_analyse"] == 6
    assert results(client, survey)[0]["total"]["positive"] is None
    for _ in range(2):
        client.post(f"/api/surveys/{survey['id']}/analyse")
    assert results(client, survey)[0]["total"]["positive"] == 100


def test_nfr_prv_14_the_model_gets_texts_without_names_groups_or_identifiers(client, db, company, staff, model, new_survey,
                                                                            answer, finish):
    survey = new_survey()
    for i, person in enumerate(staff.engineering):
        answer(person, survey, text=["Lena's meetings are long. Write to me: deniz@company.com", "Fine"][i > 0])
    tags = [{"id": i, "sentiment": "negative", "topics": ["communication", "Lena is a bad manager"]} for i in range(1, 6)]
    model.says(json.dumps({"answers": tags}))  # an invented topic, and one text was left out
    finish(survey)
    sent = json.loads(model.payloads[0])["messages"][-1]["content"]
    assert "[NAME] meetings are long" in sent
    assert not [w for w in ("Lena", "deniz", "Engineering", "Pulse", survey["questions"][3]["text"]) if w in sent]
    data, _rows = results(client, survey)
    topic, = data["total"]["topics"]
    assert topic["topic"] == "communication" and topic["count"] in (5, 6)  # the word list read the sixth text
    assert "bad manager" not in json.dumps(data) and data["lexicon_used"]


def test_nfr_prv_14_texts_of_a_survey_without_results_are_not_sent(db, staff, model, new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering[:3]:
        answer(person, survey, text="Only three of us wrote something")
    assert finish(survey)["texts_to_analyse"] == 0
    assert model.payloads == [] and {a.text for a in db.query(SurveyAnswer).populate_existing()} == {None}


@pytest.mark.parametrize("text, mood, topic", [
    ("My manager is supportive and fair", "positive", "management"),
    ("I am not happy with my salary", "negative", "pay and benefits"),
    ("Never a problem with the laptop", "positive", "tools and workplace"),
    ("We meet on Mondays", "neutral", None)])
def test_fr_ai_21_word_list_without_a_model(text, mood, topic):
    tag = sentiment.by_words(1, text)
    assert tag.sentiment == mood and tag.topics == ([topic] if topic else [])


# ---------- FR-AI-23, FR-AI-24: dashboard and other modules ----------

def test_fr_ai_23_dashboard_by_role(client, company, staff, as_person, make_user, login, new_survey, answer, finish):
    for likert, enps in ((3, 5), (5, 10)):
        survey = new_survey()
        for person in staff.engineering:
            answer(person, survey, likert=likert, enps=enps)
        for person in staff.sales:
            answer(person, survey, likert=2, enps=7)
        finish(survey)
    make_user("ceo@hrm.local", "executive")
    for sign_in in (lambda: as_person(company.hr), lambda: login("ceo@hrm.local")):
        sign_in()
        board = client.get("/api/engagement").json()
        assert board["scope"] == "Whole company" and len(board["trend"]) == 2
        rows = {d["name"]: d for d in board["latest"]["departments"]}
        assert (rows["Engineering"]["score"], rows["Engineering"]["enps"], rows["Engineering"]["participation"]) == (100, 100, 100)
        assert (rows["Sales"]["score"], rows["Sales"]["enps"], rows["Sales"]["participation"]) == (25, 0, 77.8)
        first = board["latest"]["total"]["questions"][0]
        assert first["average"] == 3.38 and first["distribution"] == {"1": 0, "2": 7, "3": 0, "4": 0, "5": 6}

    as_person(company.lead)  # only the department that reports to her completely
    board = client.get("/api/engagement").json()
    assert [p["score"] for p in board["trend"]] == [50, 100] and board["latest"]["total"]["responses"] == 6
    assert [d["name"] for d in board["latest"]["departments"]] == ["Engineering"]
    as_person(company.dev)
    assert client.get("/api/engagement").status_code == 403


def test_nfr_prv_14_a_manager_sees_only_departments_that_report_to_them_completely(client, company, staff, as_person,
                                                                                  new_survey, answer, finish):
    survey = new_survey()
    for person in staff.engineering:
        answer(person, survey)
    finish(survey)
    assert client.patch(f"/api/employees/{company.other.employee_id}",
                        json={"manager_id": staff.sales[0].employee_id}).status_code == 200
    as_person(company.lead)
    board = client.get("/api/engagement").json()
    assert board["trend"] == [] and board["latest"] is None


def test_fr_ai_24_engagement_by_department_for_other_modules(db, staff, new_survey, answer, finish):
    for likert, people in ((4, staff.engineering + staff.sales[:5]), (2, staff.engineering + staff.sales[:4])):
        survey = new_survey()
        for person in people:
            answer(person, survey, likert=likert)
        finish(survey)
    db.expire_all()
    found = {d.department_name: d for d in engagement_by_department(db, (TODAY, TODAY))}
    # In the second survey both groups are hidden, so only the first one counts.
    assert {n: (d.surveys, d.responses, d.score, d.enps) for n, d in found.items()} \
        == {"Engineering": (1, 6, 75, 100), "Sales": (1, 5, 75, 100)}
    assert engagement_by_department(db, (date(2020, 1, 1), date(2020, 12, 31))) == []


# ---------- FR-AI-22: recognition programs ----------

@pytest.fixture
def campaign(client, company, as_person):
    as_person(company.hr)
    response = client.post("/api/recognition/campaigns", json={
        "title": "Stars of the quarter", "categories": ["Teamwork", "Innovation"], "starts_on": str(TODAY),
        "ends_on": str(NEXT_WEEK)})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def nominate(client, as_person, campaign):
    def _nominate(nominator, nominee, category="Teamwork", reason="Always helps the whole team", status=201):
        as_person(nominator)
        response = client.post(f"/api/recognition/campaigns/{campaign['id']}/nominations", json={
            "category": category, "employee_id": nominee.employee_id, "reason": reason})
        assert response.status_code == status, response.text
        return response.json()
    return _nominate


def test_fr_ai_22_from_nominations_to_the_wall(client, db, company, as_person, campaign, nominate):
    nominate(company.lead, company.dev)
    nominate(company.other, company.dev, reason="Solved our worst bug")
    nominate(company.dev, company.other)
    as_person(company.lead)
    note = {"employee_id": company.dev.employee_id, "kind": "recognition", "text": "Thanks!"}
    assert client.post("/api/feedback-notes", json=note).status_code == 201
    as_person(company.hr)
    url = f"/api/recognition/campaigns/{campaign['id']}"
    nominees = client.get(f"{url}/nominees").json()
    assert [(n["full_name"], len(n["nominations"]), n["recognition_notes"]) for n in nominees]         == [("Deniz Test", 2, 1), ("Omer Test", 1, 0)]

    winner = {"category": "Teamwork", "employee_id": company.dev.employee_id, "citation": "Keeps us together"}
    assert client.post(f"{url}/announce", json={"winners": [winner | {"category": "Innovation"}]}).status_code == 422
    assert client.post(f"{url}/announce", json={"winners": [winner, winner]}).status_code == 422
    assert client.post(f"{url}/announce", json={"winners": [winner]}).json()["status"] == "announced"
    assert client.post(f"{url}/announce", json={"winners": [winner]}).status_code == 409
    nominate(company.lead, company.other, category="Innovation", status=409)

    told = {n.user_id: n.title for n in db.query(Notification).filter(Notification.link == "/recognition.html")}
    assert told == {company.dev.user_id: "Congratulations, you won an award",
                    company.lead.user_id: "Someone in your team won an award"}
    as_person(company.recruiter)
    wall = client.get("/api/recognition/wall").json()
    assert [(w["full_name"], w["category"], w["citation"]) for w in wall] == [("Deniz Test", "Teamwork", "Keeps us together")]
    assert "bug" not in json.dumps(wall)  # reasons are not public
    assert db.query(AuditLog).filter_by(action="campaign.announced").one().actor_email == company.hr.email


def test_fr_ai_22_rules_for_nominations(client, company, as_person, campaign, nominate):
    nominate(company.dev, company.dev, status=422)
    nominate(company.dev, company.lead, category="Best dressed", status=422)
    nominate(company.dev, company.lead, reason="Nice", status=422)
    nominate(company.dev, company.lead)
    nominate(company.dev, company.other, status=409)  # one nomination per category
    nominate(company.dev, company.other, category="Innovation")
    assert len(client.get("/api/recognition/nominations/mine").json()) == 2
    mine = client.get("/api/recognition/campaigns").json()[0]
    assert (mine["status"], mine["my_categories"]) == ("open", ["Teamwork", "Innovation"])
    url = f"/api/recognition/campaigns/{campaign['id']}"
    assert client.get(f"{url}/nominees").status_code == client.post(f"{url}/announce", json={"winners": []}).status_code == 403
    as_person(company.hr)
    assert client.delete(url).status_code == 409


def test_fr_ai_22_hr_members_cannot_select_themselves(client, db, company, as_person, campaign, nominate):
    from app.platform.users.models import User

    nominate(company.lead, company.dev)
    db.get(User, company.dev.user_id).set_roles(["employee", "hr"])
    db.commit()
    as_person(company.dev)
    url = f"/api/recognition/campaigns/{campaign['id']}"
    assert client.get(f"{url}/nominees").json() == []
    winner = {"category": "Teamwork", "employee_id": company.dev.employee_id}
    assert client.post(f"{url}/announce", json={"winners": [winner]}).status_code == 403
