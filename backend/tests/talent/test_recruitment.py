"""Recruitment & applicant tracking (FR-TAL-01…06, FR-TAL-16) and its quality requirements."""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, text

from app.talent.recruitment import screening
from app.talent.recruitment.models import Application
from tests.talent.conftest import PDF, apply

NEXT_WEEK = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0).isoformat()
ALL_FOURS = {"Technical skills": 4, "Communication": 4, "Problem solving": 4, "Team fit": 4}


def notifications(client):
    return client.get("/api/notifications").json()["items"]


def advance(client, application_id, *stages):
    for stage in stages:
        response = client.post(f"/api/applications/{application_id}/stage", json={"stage": stage})
        assert response.status_code == 200, response.text
    return response.json()


def applied(client, open_posting, candidate, as_person, company, skills=None):
    """An open posting and one application to it. Leaves the recruiter signed in."""
    posting_id = open_posting()
    candidate()
    response = apply(client, posting_id, skills or [(company.python, 4), (company.sql, 2)])
    assert response.status_code == 201, response.text
    as_person(company.recruiter)
    return posting_id, response.json()["id"]


# ---------- FR-TAL-01: requisitions and postings ----------

def test_fr_tal_01_manager_requests_hr_approves_recruiter_publishes(client, company, as_person):
    as_person(company.lead)
    created = client.post("/api/requisitions", json={"position_id": company.dev_position, "seats": 2,
                                                     "reason": "New product team"})
    assert created.status_code == 201, created.text
    req = created.json()
    assert req["status"] == "pending" and req["hiring_manager_id"] == company.lead.employee_id
    assert client.post(f"/api/requisitions/{req['id']}/approve", json={}).status_code == 403  # not HR
    assert [r["id"] for r in client.get("/api/requisitions").json()["items"]] == [req["id"]]

    as_person(company.recruiter)
    assert client.post(f"/api/requisitions/{req['id']}/posting",
                       json={"description": "A long enough description."}).status_code == 409  # not approved

    as_person(company.hr)
    assert any(n["title"] == "Job requisition to review" for n in notifications(client))
    assert client.get(f"/api/requisitions/{req['id']}").json()["can_decide"]
    approved = client.post(f"/api/requisitions/{req['id']}/approve", json={"note": "Budget OK"})
    assert approved.json()["status"] == "approved"
    assert client.post(f"/api/requisitions/{req['id']}/approve", json={}).status_code == 409

    as_person(company.recruiter)
    posting = client.post(f"/api/requisitions/{req['id']}/posting",
                          json={"description": "Build and run our HR platform APIs.", "visibility": "external"})
    assert posting.status_code == 201
    assert posting.json()["title"] == "Backend Developer" and posting.json()["seats"] == 2
    assert {(r["competency_name"], r["level"]) for r in posting.json()["requirements"]} == {("Python", 4), ("SQL", 2)}

    as_person(company.lead)
    assert any("approved" in n["title"] for n in notifications(client))


def test_fr_tal_01_requisition_cannot_exceed_free_seats(client, company, as_person):
    as_person(company.lead)  # Backend Developer: 4 seats, 2 filled
    assert client.post("/api/requisitions", json={"position_id": company.dev_position, "seats": 3}).status_code == 409
    assert client.post("/api/requisitions", json={"position_id": company.dev_position, "seats": 2}).status_code == 201
    # The two free seats are now requested.
    assert client.post("/api/requisitions", json={"position_id": company.dev_position, "seats": 1}).status_code == 409


def test_fr_tal_01_rejection_needs_a_reason_and_nobody_decides_their_own(client, company, as_person):
    as_person(company.hr)
    own = client.post("/api/requisitions", json={"position_id": company.dev_position}).json()
    assert client.post(f"/api/requisitions/{own['id']}/approve", json={}).status_code == 403
    as_person(company.lead)
    req = client.post("/api/requisitions", json={"position_id": company.dev_position}).json()
    as_person(company.hr)
    assert client.post(f"/api/requisitions/{req['id']}/reject", json={}).status_code == 422
    assert client.post(f"/api/requisitions/{req['id']}/reject",
                       json={"note": "No budget"}).json()["status"] == "rejected"
    as_person(company.dev)  # not a manager
    assert client.post("/api/requisitions", json={"position_id": company.dev_position}).status_code == 403


# ---------- FR-TAL-02: careers page and applying ----------

def test_fr_tal_02_candidate_browses_applies_and_tracks_status(client, company, open_posting, candidate):
    posting_id = open_posting()
    client.post("/api/auth/logout")
    jobs = client.get("/api/careers/postings").json()  # no sign-in needed
    assert [j["id"] for j in jobs] == [posting_id] and jobs[0]["department_name"] == "Engineering"
    assert client.get("/api/careers/postings", params={"q": "backend"}).json()
    assert client.get("/api/careers/postings", params={"q": "marketing"}).json() == []
    assert apply(client, posting_id).status_code == 401  # applying needs a candidate account

    candidate()
    response = apply(client, posting_id, [(company.python, 3)])
    assert response.status_code == 201, response.text
    mine = client.get("/api/applications/mine").json()
    assert [(a["posting_title"], a["status_label"]) for a in mine] == [("Backend Developer", "Received")]
    assert "match_score" not in mine[0]  # applicants never see their score
    assert apply(client, posting_id).status_code == 409  # only once per job


def test_fr_tal_02_application_is_validated(client, company, open_posting, candidate):
    posting_id = open_posting()
    candidate()
    assert apply(client, posting_id, cv=None).status_code == 422
    assert apply(client, posting_id, cv=b"MZ...", content_type="application/x-msdownload",
                 filename="cv.exe").status_code == 422
    assert apply(client, posting_id, [(9999, 3)]).status_code == 422
    bad_level = client.post(f"/api/careers/postings/{posting_id}/apply", files={"cv": ("cv.pdf", PDF, "application/pdf")},
                            data={"skills": '[{"competency_id": 1, "level": 9}]'})
    assert bad_level.status_code == 422


# ---------- FR-TAL-03: screening ----------

def test_fr_tal_03_match_score_compares_skills_with_requirements(client, company, open_posting, candidate,
                                                                 as_person):
    posting_id = open_posting()
    # Requirements: Python 4, SQL 2.
    for email, skills in [("full@mail.com", [(company.python, 5), (company.sql, 2)]),     # 100
                          ("half@mail.com", [(company.python, 2), (company.sql, 3)]),     # (0.5 + 1) / 2 = 75
                          ("none@mail.com", [(company.communication, 5)])]:              # 0
        candidate(email, email.split("@")[0].title())
        assert apply(client, posting_id, skills).status_code == 201

    as_person(company.recruiter)
    ranked = client.get("/api/applications", params={"posting_id": posting_id}).json()["items"]
    assert [(a["full_name"], a["match_score"]) for a in ranked] == [("Full", 100.0), ("Half", 75.0), ("None", 0.0)]
    good = client.get("/api/applications", params={"posting_id": posting_id, "min_score": 70}).json()
    assert good["total"] == 2
    detail = client.get(f"/api/applications/{ranked[1]['id']}").json()
    python = next(s for s in detail["skill_match"] if s["competency_name"] == "Python")
    assert (python["required"], python["current"], python["gap"]) == (4, 2, 2)


def test_fr_tal_03_screener_can_be_replaced(client, company, open_posting, candidate, as_person):
    class Constant:
        def score(self, applicant, required):
            return 42.0

    posting_id = open_posting()
    screening.set_screener(Constant())
    try:
        candidate()
        apply(client, posting_id, [(company.python, 1)])
    finally:
        screening.reset_screener()
    assert screening.RuleBasedScreener().score({1: 4}, {}) is None  # no requirements, no score
    as_person(company.recruiter)
    assert client.get("/api/applications").json()["items"][0]["match_score"] == 42.0


# ---------- FR-TAL-04: pipeline ----------

def test_fr_tal_04_application_moves_forward_and_history_is_recorded(client, company, open_posting, candidate,
                                                                     as_person):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    detail = client.get(f"/api/applications/{app_id}").json()
    assert detail["stage"] == "applied" and detail["next_stages"] == ["screening", "interview", "offer", "rejected"]

    detail = advance(client, app_id, "screening", "interview")
    assert [h["to_stage"] for h in detail["history"]] == ["applied", "screening", "interview"]
    assert detail["history"][-1]["changed_by_name"] == "Rita"
    # Backwards, unknown and direct "hired" moves are refused.
    assert client.post(f"/api/applications/{app_id}/stage", json={"stage": "screening"}).status_code == 409
    assert client.post(f"/api/applications/{app_id}/stage", json={"stage": "lunch"}).status_code == 422
    assert client.post(f"/api/applications/{app_id}/stage", json={"stage": "hired"}).status_code == 422

    rejected = client.post(f"/api/applications/{app_id}/stage", json={"stage": "rejected", "note": "Not a fit"})
    assert rejected.json()["next_stages"] == [] and rejected.json()["can_hire"] is False
    assert client.post(f"/api/applications/{app_id}/stage", json={"stage": "offer"}).status_code == 409

    client.post("/api/auth/login", json={"email": "cem@mail.com", "password": "password123"})
    assert client.get("/api/applications/mine").json()[0]["status_label"] == "Not selected"
    assert any(n["body"] == "Backend Developer: Not selected." for n in notifications(client))


def test_fr_tal_04_pipeline_stages_come_from_configuration(settings, client, company, open_posting, candidate,
                                                          as_person):
    settings.talent.pipeline_stages = ["applied", "assessment", "offer"]
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    assert client.get("/api/recruitment/settings").json()["stages"] == ["applied", "assessment", "offer",
                                                                        "hired", "rejected"]
    assert advance(client, app_id, "assessment")["next_stages"] == ["offer", "rejected"]


# ---------- FR-TAL-05: interviews and scorecards ----------

def test_fr_tal_05_interviewers_submit_scorecards(client, company, open_posting, candidate, as_person):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    advance(client, app_id, "screening", "interview")
    interview = client.post(f"/api/applications/{app_id}/interviews", json={
        "scheduled_at": NEXT_WEEK, "location": "Room 3",
        "interviewer_ids": [company.lead.user_id, company.dev.user_id]})
    assert interview.status_code == 201, interview.text
    interview_id = interview.json()["id"]

    as_person(company.lead)
    assert any(n["title"] == "You are an interviewer" for n in notifications(client))
    mine = client.get("/api/interviews/mine").json()
    assert len(mine) == 1 and not mine[0]["submitted"] and mine[0]["interview"]["applicant_name"] == "Cem Aday"
    missing = client.post(f"/api/interviews/{interview_id}/scorecard",
                          json={"ratings": {"Communication": 4}, "recommendation": "hire"})
    assert missing.status_code == 422
    done = client.post(f"/api/interviews/{interview_id}/scorecard",
                       json={"ratings": ALL_FOURS, "recommendation": "hire", "comment": "Strong"})
    assert done.status_code == 200 and done.json()["submitted"]
    assert client.post(f"/api/interviews/{interview_id}/scorecard",
                       json={"ratings": ALL_FOURS, "recommendation": "hire"}).status_code == 409

    as_person(company.other)  # not on the panel
    assert client.post(f"/api/interviews/{interview_id}/scorecard",
                       json={"ratings": ALL_FOURS, "recommendation": "hire"}).status_code == 404

    as_person(company.dev)  # each interviewer sees only their own scorecard
    assert [c["interviewer_name"] for c in client.get("/api/interviews/mine").json()[0]["interview"]["scorecards"]] \
        == ["Deniz Test"]
    client.post(f"/api/interviews/{interview_id}/scorecard",
                json={"ratings": {**ALL_FOURS, "Team fit": 2}, "recommendation": "no_hire"})

    as_person(company.recruiter)
    result = client.get(f"/api/applications/{app_id}").json()["interviews"][0]
    assert result["status"] == "completed" and result["average_rating"] == 3.75
    assert {c["recommendation"] for c in result["scorecards"]} == {"hire", "no_hire"}


def test_fr_tal_05_recruiter_finds_interviewers_among_staff_only(client, company, candidate, as_person):
    candidate("lena.candidate@mail.com", "Lena Outside")
    as_person(company.recruiter)
    found = client.get("/api/recruitment/interviewers", params={"q": "lena"}).json()
    assert [p["email"] for p in found] == ["lena@company.com"]  # the candidate is not offered
    assert set(found[0]) == {"id", "full_name", "email"}      # no other personal data
    as_person(company.dev)
    assert client.get("/api/recruitment/interviewers").status_code == 403


def test_fr_tal_05_interview_rules(client, company, open_posting, candidate, as_person):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert client.post(f"/api/applications/{app_id}/interviews",
                       json={"scheduled_at": past, "interviewer_ids": [company.lead.user_id]}).status_code == 422
    cand = client.get(f"/api/applications/{app_id}").json()  # the applicant is not staff
    applicant_user = client.app.state.database.session_factory().scalar(
        select(Application.applicant_user_id).where(Application.id == cand["id"]))
    assert client.post(f"/api/applications/{app_id}/interviews",
                       json={"scheduled_at": NEXT_WEEK, "interviewer_ids": [applicant_user]}).status_code == 422
    interview = client.post(f"/api/applications/{app_id}/interviews",
                            json={"scheduled_at": NEXT_WEEK, "interviewer_ids": [company.lead.user_id]}).json()
    # Rejecting the application cancels its scheduled interviews.
    advance(client, app_id, "rejected")
    assert client.get(f"/api/applications/{app_id}").json()["interviews"][0]["status"] == "cancelled"
    as_person(company.lead)
    assert client.get("/api/interviews/mine").json() == []
    assert client.post(f"/api/interviews/{interview['id']}/scorecard",
                       json={"ratings": ALL_FOURS, "recommendation": "hire"}).status_code == 409


# ---------- FR-TAL-06: hiring ----------

def test_fr_tal_06_hiring_creates_the_employee_through_core_hr(client, company, open_posting, candidate, as_person,
                                                              login):
    posting_id, app_id = applied(client, open_posting, candidate, as_person, company)
    start = str(date.today() + timedelta(days=14))
    assert client.post(f"/api/applications/{app_id}/hire", json={"start_date": start}).status_code == 409  # not at offer
    detail = advance(client, app_id, "screening", "interview", "offer")
    assert detail["can_hire"]

    hired = client.post(f"/api/applications/{app_id}/hire", json={"start_date": start})
    assert hired.status_code == 201, hired.text
    result = hired.json()
    # The candidate's existing account is reused, so there is no temporary password.
    assert result["temporary_password"] is None and not result["internal"]
    assert client.get(f"/api/applications/{app_id}").json()["stage"] == "hired"

    as_person(company.hr)
    employee = client.get(f"/api/employees/{result['employee_id']}").json()
    assert (employee["full_name"], employee["position_title"], employee["manager_id"], employee["hire_date"]) == \
        ("Cem Aday", "Backend Developer", company.lead.employee_id, start)
    # One seat: the requisition and the posting are closed.
    req = client.get("/api/requisitions").json()["items"][0]
    assert (req["status"], req["filled"]) == ("closed", 1)
    client.post("/api/auth/logout")
    assert client.get(f"/api/careers/postings/{posting_id}").status_code == 404

    login("cem@mail.com")  # the candidate is now an employee
    assert client.get("/api/employees/me").json()["id"] == result["employee_id"]
    assert any(n["title"] == "Good news about your application" for n in notifications(client))
    as_person(company.lead)
    assert any(n["title"] == "New team member" for n in notifications(client))


def test_fr_tal_06_more_seats_keep_the_posting_open(client, company, open_posting, candidate, as_person):
    posting_id = open_posting(seats=2)
    candidate()
    app_id = apply(client, posting_id, [(company.python, 4)]).json()["id"]
    as_person(company.recruiter)
    advance(client, app_id, "offer")
    assert client.post(f"/api/applications/{app_id}/hire", json={
        "start_date": str(date.today()), "work_email": "cem.aday@company.com"}).json()["temporary_password"]
    req = client.get("/api/requisitions").json()["items"][0]
    assert (req["status"], req["filled"]) == ("approved", 1)
    assert client.get(f"/api/postings/{posting_id}").json()["status"] == "published"


def test_nfr_rel_03_failed_hire_saves_nothing(client, company, open_posting, candidate, as_person, db):
    posting_id, app_id = applied(client, open_posting, candidate, as_person, company)
    advance(client, app_id, "offer")
    # HR fills the last free seats directly, so Core HR refuses the hire.
    as_person(company.hr)
    for name in ("Ali", "Ece"):
        assert client.post("/api/employees", json={
            "first_name": name, "last_name": "Direct", "email": f"{name.lower()}@company.com",
            "position_id": company.dev_position, "hire_date": str(date.today())}).status_code == 201

    as_person(company.recruiter)
    response = client.post(f"/api/applications/{app_id}/hire", json={"start_date": str(date.today())})
    assert response.status_code == 409
    detail = client.get(f"/api/applications/{app_id}").json()
    assert detail["stage"] == "offer" and [h["to_stage"] for h in detail["history"]][-1] == "offer"
    assert client.get("/api/requisitions").json()["items"][0]["filled"] == 0
    assert client.get(f"/api/postings/{posting_id}").json()["status"] == "published"
    assert db.execute(text("SELECT count(*) FROM employees WHERE email = 'cem@mail.com'")).scalar_one() == 0
    assert db.execute(text("SELECT count(*) FROM checklists WHERE employee_name = 'Cem Aday'")).scalar_one() == 0


# ---------- FR-TAL-16: internal mobility ----------

def test_fr_tal_16_employee_applies_internally_and_moves_position(client, company, open_posting, as_person):
    posting_id = open_posting(position_id=company.lead_position, visibility="internal")
    as_person(company.lead)
    client.put(f"/api/competencies/employees/{company.dev.employee_id}",
               json={"items": [{"competency_id": company.python, "level": 5}]})

    client.post("/api/auth/logout")
    assert client.get("/api/careers/postings").json() == []  # internal postings are not public
    assert client.get(f"/api/careers/postings/{posting_id}").status_code == 404

    as_person(company.dev)
    board = client.get("/api/postings/internal").json()
    assert [p["id"] for p in board] == [posting_id] and not board[0]["applied"]
    response = client.post(f"/api/postings/{posting_id}/apply", json={"cover_letter": "Ready to lead"})
    assert response.status_code == 201, response.text
    assert client.get("/api/postings/internal").json()[0]["applied"]

    as_person(company.recruiter)
    app = client.get("/api/applications").json()["items"][0]
    assert app["internal"] and app["full_name"] == "Deniz Test"
    detail = client.get(f"/api/applications/{app['id']}").json()
    assert detail["skills"] == [{"competency_id": company.python, "level": 5}]  # taken from the assessment
    advance(client, app["id"], "offer")
    start = str(date.today() + timedelta(days=1))
    result = client.post(f"/api/applications/{app['id']}/hire", json={"start_date": start}).json()
    assert result["internal"] and result["employee_id"] == company.dev.employee_id

    as_person(company.hr)
    employee = client.get(f"/api/employees/{company.dev.employee_id}").json()
    assert employee["position_title"] == "Engineering Lead"
    history = client.get(f"/api/employees/{company.dev.employee_id}/history").json()
    assert any(h["start_date"] == start and h["position_title"] == "Engineering Lead" for h in history)


def test_fr_tal_16_internal_application_rules(client, company, open_posting, as_person):
    posting_id = open_posting(visibility="internal")  # Backend Developer
    as_person(company.dev)  # already a Backend Developer
    assert client.post(f"/api/postings/{posting_id}/apply", json={}).status_code == 409
    external = open_posting(visibility="external", position_id=company.lead_position)
    as_person(company.dev)
    assert client.post(f"/api/postings/{external}/apply", json={}).status_code == 404


# ---------- Quality requirements ----------

def test_nfr_prv_05_recruiters_see_no_salaries_and_candidates_see_only_their_own(client, company, open_posting,
                                                                                candidate, as_person):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    for path in (f"/api/employees/{company.dev.employee_id}/contracts",
                 f"/api/employees/{company.dev.employee_id}/sensitive"):
        assert client.get(path).status_code == 403

    candidate("other@mail.com", "Other Person")
    assert client.get("/api/applications/mine").json() == []
    assert client.get(f"/api/applications/{app_id}").status_code == 403
    assert client.get("/api/applications").status_code == 403
    assert client.get(f"/api/applications/{app_id}/cv").status_code == 403
    assert client.get("/api/postings").status_code == 403


def test_nfr_sec_05_careers_endpoints_and_cv_storage(settings, client, company, open_posting, candidate, as_person):
    internal = open_posting(visibility="internal")
    as_person(company.recruiter)
    closed = open_posting(visibility="external", position_id=company.lead_position)
    as_person(company.recruiter)
    client.post(f"/api/postings/{closed}/close")
    client.post("/api/auth/logout")
    assert client.get("/api/careers/postings").json() == []
    assert client.get(f"/api/careers/postings/{internal}").status_code == 404
    assert client.get(f"/api/careers/postings/{closed}").status_code == 404

    posting_id = open_posting(visibility="both")
    candidate()
    big = b"%PDF" + b"0" * (settings.talent.max_cv_mb * 1024 * 1024)
    assert apply(client, posting_id, cv=big).status_code == 422
    assert apply(client, posting_id, filename="../../etc/passwd.pdf").status_code == 201
    stored = [p.name for p in (settings.uploads_path / "cv").iterdir()]
    assert len(stored) == 1 and stored[0].endswith(".pdf") and "passwd" not in stored[0]

    as_person(company.recruiter)
    app_id = client.get("/api/applications").json()["items"][0]["id"]
    cv = client.get(f"/api/applications/{app_id}/cv")
    assert cv.status_code == 200 and cv.content == PDF
    client.post("/api/auth/login", json={"email": "admin@hrm.local", "password": "admin12345"})  # audit log
    assert client.get("/api/audit", params={"action": "application.cv_downloaded"}).json()["total"] == 1


def test_nfr_prv_07_rejected_candidates_are_anonymized_after_retention(settings, client, company, open_posting,
                                                                      candidate, as_person, db):
    _, app_id = applied(client, open_posting, candidate, as_person, company)
    advance(client, app_id, "rejected")
    as_person(company.hr)
    assert client.post("/api/applications/anonymize").json() == {"anonymized": 0}  # still within 12 months

    # Thirteen months later:
    thirteen_months_ago = datetime.now(timezone.utc) - timedelta(days=30 * 13)
    db.execute(text("UPDATE applications SET stage_changed_at = :t"),
               {"t": thirteen_months_ago.strftime("%Y-%m-%d %H:%M:%S.%f")})
    db.commit()
    assert client.post("/api/applications/anonymize").json() == {"anonymized": 1}
    as_person(company.recruiter)
    detail = client.get(f"/api/applications/{app_id}").json()
    assert detail["full_name"] == "Anonymized applicant" and detail["anonymized"]
    assert detail["phone"] is None and detail["cover_letter"] is None and not detail["has_cv"]
    assert "cem@mail.com" not in detail["email"]
    assert not any((settings.uploads_path / "cv").iterdir())
