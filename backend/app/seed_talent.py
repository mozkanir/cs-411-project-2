"""Demo data for Module 2 – Talent Acquisition & Development.

Called by ``app/seed.py`` after the Core HR data exists. Like ``seed.py`` it writes the
tables directly (it is a data generator, not a business module).

What it creates:
- a competency catalog, required levels for every position and assessed levels for
  every active employee;
- recruitment: an open Backend Developer job with a full pipeline (scores, interviews,
  scorecards, one applicant at the offer stage ready to hire), a Sales job, an internal
  Engineering Manager job the demo employee applied to, a requisition waiting for HR
  approval and a rejected one;
- a demo candidate account with an upcoming interview, where the demo employee and
  manager are the interviewers (so "My interviews" has a scorecard to fill in).
"""

import json
import random
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.employees.models import Employee, EmploymentStatus, JobHistory, Qualification
from app.core_hr.organization.models import Department, Position
from app.platform.users.models import User
from app.talent.competencies.models import Competency, EmployeeCompetency, PositionCompetency
from app.talent.career.models import (
    CareerPath,
    CareerPathStep,
    CriticalPosition,
    PotentialRating,
    Readiness,
    Successor,
)
from app.talent.learning.models import Enrollment, EnrollmentStatus, TrainingCompetency, TrainingProgram
from app.talent.onboarding import service as onboarding_service
from app.talent.onboarding.models import ChecklistKind
from app.talent.performance.models import (
    CycleStatus,
    FeedbackNote,
    FeedbackRequest,
    FeedbackStatus,
    Goal,
    KeyResult,
    Relationship,
    Review,
    ReviewCycle,
    ReviewStatus,
)
from app.talent.recruitment import screening
from app.talent.recruitment.models import (
    HIRED,
    REJECTED,
    Application,
    Interview,
    InterviewStatus,
    JobPosting,
    JobRequisition,
    PostingStatus,
    RequisitionStatus,
    Scorecard,
    StageChange,
)

DEMO_CANDIDATE = ("candidate@hrm.demo", "Cansu Yalın")

CATALOG = {
    "Technical": ["Python", "SQL", "JavaScript", "React", "Software testing", "Cloud & DevOps", "System design"],
    "Business": ["Negotiation", "Financial analysis", "Digital marketing", "Customer service", "Process improvement",
                 "Employment law", "Recruiting"],
    "Soft skills": ["Communication", "Leadership", "Problem solving", "Teamwork"],
}

# Required levels by department code; titles containing "Senior", "Lead", "Manager", "Head" or
# "Chief" need one level more (max 5) and leadership.
BY_DEPARTMENT = {
    "BE": {"Python": 3, "SQL": 3, "Software testing": 2, "System design": 2, "Teamwork": 3},
    "FE": {"JavaScript": 3, "React": 3, "Software testing": 2, "Communication": 3},
    "QA": {"Software testing": 4, "Python": 2, "Problem solving": 3},
    "ENG": {"System design": 4, "Leadership": 3, "Cloud & DevOps": 3, "Communication": 3},
    "HR": {"Employment law": 3, "Recruiting": 3, "Communication": 4},
    "SAL": {"Negotiation": 3, "Customer service": 3, "Communication": 4},
    "MKT": {"Digital marketing": 4, "Communication": 3},
    "FIN": {"Financial analysis": 4, "SQL": 2, "Problem solving": 3},
    "OPS": {"Process improvement": 3, "Customer service": 3, "Problem solving": 3},
    "EXEC": {"Leadership": 5, "Communication": 5, "Financial analysis": 3},
}
SENIOR_WORDS = ("Senior", "Lead", "Manager", "Head", "Chief", "Architect")

# Days from application to accepted offer, by department code (past recruitment).
TIME_TO_HIRE = {"BE": (30, 56), "FE": (28, 50), "QA": (24, 44), "ENG": (40, 70), "SAL": (14, 30), "OPS": (12, 26),
                "MKT": (20, 38), "FIN": (22, 40), "HR": (20, 36)}
DEPARTMENT_GOALS = {"SAL": ("Close new deals", 20, "deals"), "OPS": ("Resolve support tickets", 120, "tickets"),
                    "MKT": ("Launch campaigns", 8, "campaigns"), "FE": ("Ship UI features", 10, "features"),
                    "QA": ("Automate regression tests", 60, "tests"), "FIN": ("Close the books on time", 6, "months"),
                    "HR": ("Fill open positions", 12, "hires")}

CANDIDATE_NAMES = [
    "Ayşe Korkmaz", "Burak Şahin", "Ceren Aydın", "Emre Yalçın", "Gizem Arslan", "Hakan Öztürk", "İrem Çelik",
    "Kaan Doğan", "Lale Kurt", "Mert Aslan", "Nazlı Polat", "Onur Kılıç", "Pınar Erdem", "Serkan Güneş",
    "Tuğba Koç", "Umut Taş", "Yasemin Bulut", "Zeynep Acar", "Barış Özdemir", "Ece Yurt", "Furkan Tekin",
    "Gamze Uçar",
]
PDF_TEMPLATE = (b"%%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
                b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R"
                b"/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
                b"4 0 obj<</Length %d>>stream\n%s\nendstream endobj\n"
                b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
                b"trailer<</Root 1 0 R>>\n%%%%EOF\n")


def _pdf(text: str) -> bytes:
    """A one-page PDF with a line of text, used as a demo CV."""
    safe = text.encode("ascii", "replace").replace(b"(", b"[").replace(b")", b"]")
    stream = b"BT /F1 18 Tf 60 780 Td (" + safe + b") Tj ET"
    return PDF_TEMPLATE % (len(stream), stream)


def _required(position: Position, department_code: str) -> dict[str, int]:
    levels = dict(BY_DEPARTMENT.get(department_code, {"Communication": 3, "Problem solving": 3}))
    if any(word in position.title for word in SENIOR_WORDS):
        levels = {name: min(5, level + 1) for name, level in levels.items()}
        levels.setdefault("Leadership", 3)
    if "Junior" in position.title:
        levels = {name: max(1, level - 1) for name, level in levels.items()}
    if "Recruiter" in position.title:
        levels["Recruiting"] = 4
    if "Payroll" in position.title:
        levels["Financial analysis"] = 3
    return levels


def _skills_story(employees, positions, codes, required, cid, stars, today):
    """Shape the assessed levels so that skills intelligence (Module 3, 3.2.4) has a story to tell. Uses its
    own random stream, so every other generated value stays the same.

    - Sales lost many people (see ``seed.py``); the newer sales staff negotiate below their role's level.
    - Cloud & DevOps is scarce: Engineering needs it, few have it (a strategic target in ``seed_analytics``).
    - Employment law has one expert, the Head of People & Culture, and no training develops it.
    - System design has three experts (level 5): the Head of Engineering, one Software Architect and the senior backend
      developer of the retention story (3.2.3), who has a high attrition risk and is the best internal match
      for the open Engineering Manager job.
    """
    skill_rng = random.Random(len(employees) * 13 + 5)
    titles = {p.id: p.title for p in positions}
    cloud, nego, law, design = (cid["Cloud & DevOps"], cid["Negotiation"], cid["Employment law"],
                                cid["System design"])
    architects = sorted(e.id for e in employees if titles[e.position_id] == "Software Architect")
    design_experts = set(stars) | set(architects[:1]) | {e.id for e in employees
                                                        if titles[e.position_id] == "Head of Engineering"}

    def shape(employee, levels: dict[int, int]) -> None:
        code, title = codes[employee.department_id], titles[employee.position_id]
        need = required.get(employee.position_id, {})
        if code == "SAL" and nego in need and (today - employee.hire_date).days < 540 and skill_rng.random() < 0.8:
            levels[nego] = max(1, need[nego] - skill_rng.choice([1, 1, 2]))
        if employee.id in stars:
            pass
        elif cloud in need:
            if skill_rng.random() < 0.55:
                levels[cloud] = max(1, min(levels[cloud], 2))
        elif code in ("BE", "FE", "QA") and skill_rng.random() < 0.45:
            levels[cloud] = skill_rng.choice([1, 2, 2, 3])
        if law in levels and title != "Head of People & Culture":
            levels[law] = min(levels[law], 3)
        if employee.id in design_experts:
            levels[design] = 5
        elif design in levels:
            levels[design] = min(levels[design], 3)
        if employee.id in stars:  # a top backend developer who could lead a team
            levels.update({cid["Python"]: 5, cid["SQL"]: 4, cid["Leadership"]: 4, cid["Communication"]: 4,
                           cloud: 3})

    return shape


def populate(db: Session, rng, settings: Settings | None, password_hash: str, demo: dict[str, str],
             propensity: dict[int, float] | None = None, stars: set[int] | None = None) -> dict:
    """``demo`` maps demo roles to emails (from ``seed.DEMO_ACCOUNTS``). ``propensity`` (employee → 0…1,
    see ``seed.py``) lowers some ratings of people likely to leave; ``stars`` get the top rating and
    a high potential (the retention story of Module 3)."""
    propensity, stars = propensity or {}, stars or set()
    utc = timezone.utc
    now = datetime.now(utc)
    today = date.today()

    def ago(days: float, hour: int = 10) -> datetime:
        return (now - timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)

    # ----- Competency catalog -----
    competencies: dict[str, Competency] = {}
    for category, names in CATALOG.items():
        for name in names:
            competencies[name] = Competency(name=name, category=category, description=None)
    db.add_all(competencies.values())
    db.flush()
    cid = {name: c.id for name, c in competencies.items()}

    # ----- Required levels per position -----
    codes = {d.id: d.code for d in db.scalars(select(Department))}
    positions = list(db.scalars(select(Position)))
    required: dict[int, dict[int, int]] = {}
    for position in positions:
        levels = _required(position, codes[position.department_id])
        required[position.id] = {cid[name]: level for name, level in levels.items()}
        db.add_all(PositionCompetency(position_id=position.id, competency_id=cid[name], required_level=level)
                   for name, level in levels.items())

    # ----- Assessed levels of active employees (by their manager) -----
    users = {u.id: u for u in db.scalars(select(User))}
    employees = list(db.scalars(select(Employee).where(Employee.status == EmploymentStatus.ACTIVE)))
    by_id = {e.id: e for e in employees}
    story = _skills_story(employees, positions, codes, required, cid, stars, today)
    assessed = 0
    for employee in employees:
        manager = by_id.get(employee.manager_id)
        # Most people meet most requirements of their role (the 7-way draw keeps the random stream unchanged).
        levels = {c: max(1, min(5, lvl + rng.choice([-1, 0, 0, 0, 0, 1, 1])))
                  for c, lvl in required.get(employee.position_id, {}).items()}
        for extra in rng.sample(list(cid.values()), 2):
            levels.setdefault(extra, rng.randint(1, 4))
        story(employee, levels)
        for competency_id, level in levels.items():
            db.add(EmployeeCompetency(
                employee_id=employee.id, competency_id=competency_id, level=level,
                assessed_by_id=manager.user_id if manager else None,
                assessed_by_name=users[manager.user_id].full_name if manager else "HR",
                created_at=ago(rng.randint(10, 120)), updated_at=ago(rng.randint(1, 60))))
            assessed += 1
    db.flush()

    # ----- People used in the recruitment demo -----
    def user_by_email(email: str) -> User:
        return db.scalar(select(User).where(User.email == email))

    def employee_of(user: User) -> Employee:
        return db.scalar(select(Employee).where(Employee.user_id == user.id))

    hr_user, manager_user = user_by_email(demo["hr"]), user_by_email(demo["manager"])
    executive_user = user_by_email(demo["executive"])
    recruiter_user, employee_user = user_by_email(demo["recruiter"]), user_by_email(demo["employee"])
    manager_employee, employee_record = employee_of(manager_user), employee_of(employee_user)

    def position(title: str) -> Position:
        return db.scalar(select(Position).where(Position.title == title))

    active_count: dict[int, int] = {}
    for e in employees:
        active_count[e.position_id] = active_count.get(e.position_id, 0) + 1

    def requisition(title: str, seats: int, status: str, requested_by: User, days_ago: int, reason: str,
                    note: str | None = None) -> JobRequisition:
        pos = position(title)
        # Make sure the position has the free seats the requisition asks for (FR-TAL-01 rule).
        pos.planned_headcount = max(pos.planned_headcount, active_count.get(pos.id, 0) + seats)
        manager = employee_of(requested_by)
        req = JobRequisition(
            position_id=pos.id, position_title=pos.title, department_name=db.get(Department, pos.department_id).name,
            seats=seats, status=status, reason=reason, hiring_manager_id=manager.id if manager else None,
            requested_by_id=requested_by.id, requested_by_name=requested_by.full_name,
            decided_by_name=hr_user.full_name if status != RequisitionStatus.PENDING else None,
            decided_at=ago(days_ago - 1) if status != RequisitionStatus.PENDING else None, decision_note=note,
            created_at=ago(days_ago), updated_at=ago(days_ago))
        db.add(req)
        db.flush()
        return req

    def posting(req: JobRequisition, visibility: str, days_ago: int, description: str, location: str) -> JobPosting:
        post = JobPosting(requisition_id=req.id, position_id=req.position_id, title=req.position_title,
                          department_name=req.department_name, description=description, location=location,
                          employment_type="Full-time", visibility=visibility, status=PostingStatus.PUBLISHED,
                          closes_on=today + timedelta(days=30), created_at=ago(days_ago), updated_at=ago(days_ago))
        db.add(post)
        db.flush()
        return post

    cv_folder = settings.uploads_path / "cv" if settings else None
    names = iter(CANDIDATE_NAMES)

    def candidate_user(full_name: str, email: str | None = None) -> User:
        email = email or full_name.lower().replace(" ", ".").translate(str.maketrans("çğıöşüİ", "cgiosui")) + "@mail.com"
        user = User(email=email, full_name=full_name, password_hash=password_hash, is_active=True,
                    created_at=ago(40), updated_at=ago(40))
        user.set_roles(["candidate"])
        db.add(user)
        db.flush()
        return user

    def apply(post: JobPosting, user: User, stage: str, days_ago: float, skill_bias: int, employee=None,
              cover: str | None = None) -> Application:
        need = required[post.position_id]
        skills = {c: max(1, min(5, level + skill_bias + rng.choice([-1, 0, 0, 1]))) for c, level in need.items()
                  if rng.random() > 0.15}
        key = None
        if cv_folder is not None and employee is None:
            cv_folder.mkdir(parents=True, exist_ok=True)
            key = f"demo{post.id:03d}{user.id:05d}.pdf"
            (cv_folder / key).write_bytes(_pdf(f"Curriculum Vitae - {user.full_name}"))
        app = Application(
            posting_id=post.id, applicant_user_id=user.id, employee_id=employee.id if employee else None,
            full_name=user.full_name, email=user.email,
            phone=f"+90 5{rng.randint(30, 59)} {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}",
            cover_letter=cover or rng.choice([
                "I have followed your product for a while and would love to help it grow.",
                "My last role was very close to this one, and I am ready for the next step.",
                "I enjoy working in small teams that own their work from start to finish.",
                None]),
            skills=json.dumps([{"competency_id": c, "level": lvl} for c, lvl in skills.items()]),
            match_score=screening.score(skills, need), stage="applied",
            cv_storage_key=key, cv_filename="cv.pdf" if key else None,
            cv_content_type="application/pdf" if key else None,
            created_at=ago(days_ago), updated_at=ago(days_ago), stage_changed_at=ago(days_ago))
        db.add(app)
        db.flush()
        db.add(StageChange(application_id=app.id, from_stage=None, to_stage="applied", changed_by_id=user.id,
                           changed_by_name=user.full_name, created_at=ago(days_ago), updated_at=ago(days_ago)))
        path = ["screening", "interview", "offer"]
        target = path.index(stage) + 1 if stage in path else (rng.randint(0, 2) if stage == "rejected" else 0)
        when = days_ago
        previous = "applied"
        for step in path[:target]:
            when = max(0.5, when - rng.uniform(1, 4))
            db.add(StageChange(application_id=app.id, from_stage=previous, to_stage=step, changed_by_id=recruiter_user.id,
                               changed_by_name=recruiter_user.full_name, created_at=ago(when), updated_at=ago(when)))
            previous = step
        if stage == "rejected":
            when = max(0.5, when - rng.uniform(1, 3))
            db.add(StageChange(application_id=app.id, from_stage=previous, to_stage="rejected",
                               changed_by_id=recruiter_user.id, changed_by_name=recruiter_user.full_name,
                               note=rng.choice(["Skills do not match the role", "Salary expectation too high",
                                                "Another candidate was a better fit"]),
                               created_at=ago(when), updated_at=ago(when)))
        app.stage, app.stage_changed_at = stage, ago(when)
        return app

    def interview(app: Application, days_from_now: float, panel: list[User], ratings_bias: int | None,
                  location: str = "Meeting room 2") -> None:
        at = (now + timedelta(days=days_from_now)).replace(hour=14, minute=0, second=0, microsecond=0)
        done = ratings_bias is not None
        iv = Interview(application_id=app.id, scheduled_at=at, duration_minutes=60, location=location,
                       status=InterviewStatus.COMPLETED if done else InterviewStatus.SCHEDULED)
        db.add(iv)
        db.flush()
        criteria = settings.talent.scorecard_criteria if settings else \
            ["Technical skills", "Communication", "Problem solving", "Team fit"]
        for person in panel:
            card = Scorecard(interview_id=iv.id, interviewer_id=person.id, interviewer_name=person.full_name)
            if done:
                ratings = {c: max(1, min(5, 3 + ratings_bias + rng.choice([-1, 0, 0, 1]))) for c in criteria}
                card.ratings = json.dumps(ratings)
                card.recommendation = "hire" if sum(ratings.values()) / len(ratings) >= 3.5 else "no_hire"
                card.comment = rng.choice(["Clear thinker, explained trade-offs well.", "Good fundamentals.",
                                           "Needs more depth in system design.", "Strong collaboration signals."])
                card.submitted_at = at + timedelta(hours=2)
            db.add(card)

    # ----- 1. Backend Developer: a full pipeline -----
    senior_dev = db.scalar(select(User).join(Employee, Employee.user_id == User.id).join(Position)
                           .where(Position.title == "Senior Backend Developer", Employee.status == "active"))
    panel = [manager_user] + ([senior_dev] if senior_dev else [])
    be_req = requisition("Backend Developer", 2, RequisitionStatus.APPROVED, manager_user, 21,
                         "Two developers for the new payments service.", "Approved in the Q4 headcount plan.")
    be_post = posting(be_req, "both", 19, (
        "Join the Backend team and build the APIs behind our HR platform.\n\n"
        "You will design REST endpoints, model data with SQL, write automated tests and review code with your team.\n\n"
        "We offer hybrid work, a learning budget and private health insurance."), "Ankara / Hybrid")
    plan = [("applied", 0, 2), ("applied", -1, 3), ("applied", 1, 1), ("applied", -2, 4), ("screening", 1, 9),
            ("screening", 0, 8), ("interview", 1, 14), ("interview", 0, 12), ("offer", 1, 17),
            ("rejected", -2, 15), ("rejected", -1, 13), ("rejected", 0, 10)]
    be_apps = [apply(be_post, candidate_user(next(names)), stage, days, bias) for stage, bias, days in plan]
    for app in be_apps:
        if app.stage in ("interview", "offer"):
            interview(app, -rng.uniform(2, 5), panel, ratings_bias=1 if app.stage == "offer" else 0)

    # The demo candidate: an interview in three days, with the demo employee and manager on the panel.
    demo_candidate = candidate_user(DEMO_CANDIDATE[1], DEMO_CANDIDATE[0])
    demo_app = apply(be_post, demo_candidate, "interview", 6, 1,
                     cover="I build Python APIs for a living and would love to work on HR software.")
    interview(demo_app, 3, [manager_user, employee_user], ratings_bias=None, location="Video call")

    # ----- 2. Account Executive (Sales): external only -----
    sales_head = db.scalar(select(User).join(Employee, Employee.user_id == User.id).join(Position)
                           .where(Position.title == "Head of Sales"))
    sales_req = requisition("Account Executive", 1, RequisitionStatus.APPROVED, sales_head or hr_user, 12,
                            "Replacement for a colleague who moved to Marketing.")
    sales_post = posting(sales_req, "external", 10, (
        "Own the full sales cycle with mid-size companies: discovery, demos, negotiation and closing.\n\n"
        "You will work closely with Marketing and Customer Success."), "İstanbul")
    for stage, bias, days in [("applied", 0, 1), ("applied", -1, 2), ("screening", 1, 6), ("screening", 0, 5),
                              ("rejected", -2, 8), ("applied", 1, 3)]:
        apply(sales_post, candidate_user(next(names)), stage, days, bias)

    # ----- 3. Engineering Manager: internal only; the demo employee applied -----
    em_req = requisition("Engineering Manager", 1, RequisitionStatus.APPROVED, executive_user, 9,
                         "Internal growth opportunity for the Engineering department.")
    em_post = posting(em_req, "internal", 8, (
        "Lead a team of six engineers: plan the work, coach people and keep delivery healthy.\n\n"
        "Open to employees only. Experience with mentoring is a plus."), "Ankara")
    if employee_record and employee_record.position_id != em_post.position_id:
        apply(em_post, employee_user, "screening", 4, 0, employee=employee_record,
              cover="I have mentored two juniors this year and would like to grow into leadership.")

    # ----- 4. Requisitions for the HR approval demo -----
    requisition("QA Engineer", 1, RequisitionStatus.PENDING, manager_user, 1,
                "More releases per month need more test automation.")
    requisition("Marketing Specialist", 1, RequisitionStatus.REJECTED, manager_user, 30,
                "Campaign support for Q1.", "No budget until the next planning round.")

    # ----- 5. Past recruitment: most hires of the last two years came through the pipeline -----
    past_hires = _past_recruitment(db, rng, required, recruiter_user, hr_user, password_hash, today,
                                   set(demo.values()))
    db.commit()

    # ----- Performance: a closed cycle with final ratings and an open one in progress -----
    if today.month >= 7:
        closed_span = (date(today.year, 1, 1), date(today.year, 6, 30), f"{today.year} H1")
        open_span = (date(today.year, 7, 1), date(today.year, 12, 31), f"{today.year} H2")
    else:
        closed_span = (date(today.year - 1, 7, 1), date(today.year - 1, 12, 31), f"{today.year - 1} H2")
        open_span = (date(today.year, 1, 1), date(today.year, 6, 30), f"{today.year} H1")
    closed = ReviewCycle(name=closed_span[2], start_date=closed_span[0], end_date=closed_span[1],
                         status=CycleStatus.CLOSED)
    # The half-year before the closed cycle, so ratings have a history (Module 3 reads the rating a
    # person had at any time).
    earlier_end = closed_span[0] - timedelta(days=1)
    earlier_start = date(earlier_end.year, 1 if earlier_end.month == 6 else 7, 1)
    earlier = ReviewCycle(name=f"{earlier_end.year} {'H1' if earlier_end.month == 6 else 'H2'}",
                          start_date=earlier_start, end_date=earlier_end, status=CycleStatus.CLOSED)
    current = ReviewCycle(name=open_span[2], start_date=open_span[0], end_date=open_span[1], status=CycleStatus.OPEN)
    db.add_all([earlier, closed, current])
    db.flush()
    all_employees = list(db.scalars(select(Employee)))
    everyone = {e.id: e for e in all_employees}

    def manager_name(employee):
        manager = everyone.get(employee.manager_id)
        return users[manager.user_id].full_name if manager else None

    rating_rng = random.Random(len(all_employees))  # own stream: the other talent data stays the same
    for e in all_employees:  # final ratings of the earlier cycle
        worked = e.hire_date <= earlier_end and (e.termination_date is None or e.termination_date >= earlier_end)
        if not worked or e.manager_id is None:
            continue
        rating = 5 if e.id in stars else rating_rng.choices([1, 2, 3, 4, 5], weights=[3, 12, 50, 28, 7])[0]
        if e.id not in stars and rating_rng.random() < 0.8 * (propensity.get(e.id, 0) - 0.45):
            rating = max(1, rating - 1)
        done_at = datetime.combine(earlier_end + timedelta(days=rating_rng.randint(5, 25)), datetime.min.time(), utc)
        db.add(Review(cycle_id=earlier.id, employee_id=e.id, status=ReviewStatus.COMPLETED, self_rating=rating,
                      self_submitted_at=done_at, manager_rating=rating, manager_name=manager_name(e),
                      completed_at=done_at, self_comment="Solid half-year.", manager_comment="Consistent work."))

    rated = 0
    for e in all_employees:  # final ratings of the closed cycle
        worked = e.hire_date <= closed_span[1] and (e.termination_date is None or e.termination_date >= closed_span[1])
        if not worked or e.manager_id is None:
            continue
        rating = rng.choices([1, 2, 3, 4, 5], weights=[3, 12, 50, 28, 7])[0]
        if e.id in stars:
            rating = 5
        elif rating_rng.random() < 0.8 * (propensity.get(e.id, 0) - 0.45):
            rating = max(1, rating - 1)
        done_at = datetime.combine(closed_span[1] + timedelta(days=rng.randint(5, 25)), datetime.min.time(), utc)
        db.add(Review(cycle_id=closed.id, employee_id=e.id, status=ReviewStatus.COMPLETED,
                      self_rating=max(1, min(5, rating + rng.choice([-1, 0, 0, 1]))), self_submitted_at=done_at,
                      self_comment="Delivered my main goals and helped new colleagues.",
                      manager_rating=rating, manager_name=manager_name(e), completed_at=done_at,
                      manager_comment=rng.choice(["Reliable and consistent.", "Great progress this half.",
                                                  "Needs to focus on priorities.", "A role model for the team."])))
        rated += 1

    def goal(employee, title, kind, weight, target=None, current_value=0, unit=None, krs=()):
        db.add(Goal(cycle_id=current.id, employee_id=employee.id, title=title, kind=kind, weight=weight,
                    target_value=target, current_value=current_value, unit=unit,
                    created_by_name=users[employee.user_id].full_name,
                    key_results=[KeyResult(title=t, target=tg, current=c) for t, tg, c in krs]))

    team = [e for e in employees if e.manager_id == manager_employee.id] if manager_employee else []
    for e in employees:  # reviews of the open cycle
        status, self_rating = ReviewStatus.SELF, None
        if e.id != (employee_record.id if employee_record else None) and rng.random() < 0.35:
            status, self_rating = ReviewStatus.MANAGER, rng.randint(3, 5)
        db.add(Review(cycle_id=current.id, employee_id=e.id, status=status, self_rating=self_rating,
                      self_comment="Good half so far; I want to grow in system design." if self_rating else None,
                      self_submitted_at=ago(rng.randint(1, 10)) if self_rating else None))
    db.flush()
    for e in team:
        goal(e, "Reduce API response time", "okr", 3, krs=[("p95 latency under 200 ms", 1, rng.choice([0, 1])),
                                                         ("Add caching to 5 endpoints", 5, rng.randint(1, 5))])
        goal(e, "Close support tickets", "kpi", 1, target=40, current_value=rng.randint(10, 45), unit="tickets")
    if employee_record:
        goal(employee_record, "Mentor a junior developer", "kpi", 1, target=12, current_value=7, unit="sessions")
    for e in employees:  # one department KPI for the other teams, so goal progress is visible company-wide
        kpi = DEPARTMENT_GOALS.get(codes[e.department_id])
        if kpi and e.manager_id and e not in team:
            title, target, unit = kpi
            goal(e, title, "kpi", 1, target=target, current_value=round(target * rng.uniform(0.25, 1.05)), unit=unit)

    # 360 feedback for the demo employee: four answers, so the results are visible.
    if employee_record:
        own = db.scalar(select(Review).where(Review.cycle_id == current.id, Review.employee_id == employee_record.id))
        peers = [e for e in team if e.id != employee_record.id][:4]
        texts = [("Always happy to help with code reviews.", "Could share progress earlier."),
                 ("Explains complex topics clearly.", None),
                 ("Very reliable during releases.", "Take more time off!"),
                 ("Writes great tests.", "Speak up more in planning meetings.")]
        for peer, (good, better) in zip(peers, texts):
            db.add(FeedbackRequest(review_id=own.id, reviewer_id=peer.user_id, relationship_=Relationship.PEER,
                                   status=FeedbackStatus.SUBMITTED, rating=rng.randint(3, 5), strengths=good,
                                   improvements=better, submitted_at=ago(rng.randint(1, 5))))
        # …and the demo manager has a request to answer for another team member.
        other = next((e for e in team if e.id != employee_record.id), None)
        if other:
            their = db.scalar(select(Review).where(Review.cycle_id == current.id, Review.employee_id == other.id))
            db.add(FeedbackRequest(review_id=their.id, reviewer_id=manager_user.id,
                                   relationship_=Relationship.MANAGER, status=FeedbackStatus.PENDING))
        for author, kind, text in [(manager_user, "recognition", "Thanks for staying late to fix the release!"),
                                   (hr_user, "recognition", "Your onboarding buddy work got great feedback."),
                                   (manager_user, "development", "Try writing a short design doc before big changes.")]:
            db.add(FeedbackNote(to_employee_id=employee_record.id, from_user_id=author.id, from_name=author.full_name,
                                kind=kind, text=text, created_at=ago(rng.randint(1, 20))))

    # ----- Onboarding: the newest hires and one recent leaver -----
    onboarding_service.ensure_default_templates(db)
    newest = sorted(employees, key=lambda e: e.hire_date, reverse=True)
    newcomers = ([e for e in newest if e.manager_id == (manager_employee.id if manager_employee else None)][:1]
                 + [e for e in newest if e.manager_id][:2])
    checklists = 0
    for e in dict.fromkeys(newcomers):
        checklist = onboarding_service.create_for_employee(db, hr_user, e.id, ChecklistKind.ONBOARDING,
                                                           start=today - timedelta(days=rng.randint(3, 10)))
        for task in checklist.tasks:
            if task.due_date < today - timedelta(days=1) and rng.random() < 0.75:
                task.completed_at, task.completed_by_name = ago((today - task.due_date).days), "Demo data"
        checklists += 1
    leaver = max((e for e in all_employees if e.termination_date and e.manager_id),
                 key=lambda e: e.termination_date, default=None)
    if leaver:
        checklist = onboarding_service.create_for_employee(db, hr_user, leaver.id, ChecklistKind.OFFBOARDING,
                                                           start=today + timedelta(days=5))
        checklists += 1
    db.commit()

    # ----- Learning: programs and enrollments -----
    programs = {}
    for title, provider, delivery, hours, capacity, cert, comps, days in [
        ("Advanced Python", "PyAcademy", "Online", 24, 12, "Certified Python Developer", {"Python": 4}, 14),
        ("SQL for analysts", "DataCamp", "Online", 12, None, None, {"SQL": 3}, 7),
        ("React in depth", "Frontend Masters", "Online", 20, 15, None, {"React": 4, "JavaScript": 4}, 21),
        ("Leadership essentials", "Bilkent Executive Education", "Classroom", 16, 10,
         "Leadership Essentials Certificate", {"Leadership": 3, "Communication": 4}, 30),
        ("Negotiation skills", "Sales Academy", "Classroom", 8, 20, None, {"Negotiation": 4}, 10),
        ("Cloud & DevOps foundations", "CloudSchool", "Blended", 18, 12, "Cloud Practitioner",
         {"Cloud & DevOps": 3, "System design": 3}, 18),
        ("Test automation", "QA Guild", "Online", 14, None, None, {"Software testing": 4}, 25),
    ]:
        program = TrainingProgram(title=title, provider=provider, delivery=delivery, duration_hours=hours,
                                  capacity=capacity, certificate_name=cert, start_date=today + timedelta(days=days),
                                  description=f"{title} with hands-on exercises and a final project.",
                                  competencies=[TrainingCompetency(competency_id=cid[n], level_gained=lvl)
                                                for n, lvl in comps.items()])
        db.add(program)
        programs[title] = program
    db.flush()
    enrollments = 0

    def enroll(employee, title, status, days_ago):
        nonlocal enrollments
        program = programs[title]
        manager = everyone.get(employee.manager_id)
        decided = status != EnrollmentStatus.REQUESTED
        db.add(Enrollment(program_id=program.id, employee_id=employee.id,
                          employee_name=f"{employee.first_name} {employee.last_name}", status=status,
                          decided_by_name=users[manager.user_id].full_name if decided and manager else None,
                          decided_at=ago(days_ago - 1) if decided else None,
                          completed_at=ago(days_ago - 5) if status == EnrollmentStatus.COMPLETED else None,
                          created_at=ago(days_ago), updated_at=ago(days_ago)))
        if status == EnrollmentStatus.COMPLETED:  # like the service: the training raises the levels
            for item in program.competencies:
                row = db.scalar(select(EmployeeCompetency).where(EmployeeCompetency.employee_id == employee.id,
                                                                 EmployeeCompetency.competency_id == item.competency_id))
                if row is None:
                    db.add(EmployeeCompetency(employee_id=employee.id, competency_id=item.competency_id,
                                              level=item.level_gained, assessed_by_name="Training completed"))
                elif row.level < item.level_gained:
                    row.level, row.assessed_by_name = item.level_gained, "Training completed"
        if status == EnrollmentStatus.COMPLETED and program.certificate_name:
            db.add(Qualification(employee_id=employee.id, kind="certificate", title=program.certificate_name,
                                 institution=program.provider, obtained_on=today - timedelta(days=days_ago - 5)))
        enrollments += 1

    if employee_record:
        enroll(employee_record, "SQL for analysts", EnrollmentStatus.COMPLETED, 60)
        enroll(employee_record, "Cloud & DevOps foundations", EnrollmentStatus.REQUESTED, 2)  # for the manager
    for e in rng.sample([x for x in employees if x.manager_id and x is not employee_record], 24):
        enroll(e, rng.choice(list(programs)), rng.choice([EnrollmentStatus.APPROVED, EnrollmentStatus.APPROVED,
                                                          EnrollmentStatus.COMPLETED, EnrollmentStatus.REQUESTED]),
               rng.randint(3, 90))

    # ----- Career paths -----
    paths = 0
    for name, titles in [
        ("Backend engineering", ["Junior Backend Developer", "Backend Developer", "Senior Backend Developer",
                                 "Engineering Manager"]),
        ("Frontend engineering", ["Junior Frontend Developer", "Frontend Developer", "Senior Frontend Developer",
                                  "Engineering Manager"]),
        ("Technical leadership", ["Senior Backend Developer", "Software Architect", "Head of Engineering"]),
        ("Quality engineering", ["QA Engineer", "QA Lead", "Head of Quality Assurance"]),
        ("Sales", ["Sales Representative", "Account Executive", "Sales Manager", "Head of Sales"]),
    ]:
        found = [position(t) for t in titles]
        if all(found):
            db.add(CareerPath(name=name, description=f"The usual growth path in {name.lower()}.",
                              steps=[CareerPathStep(position_id=p.id, step_no=i + 1) for i, p in enumerate(found)]))
            paths += 1

    # ----- Potential ratings (by the manager) for the 9-box grid -----
    last_ratings = {r.employee_id: r.manager_rating for r in db.scalars(
        select(Review).where(Review.cycle_id == closed.id))}
    potentials: dict[int, str] = {}
    for e in employees:
        manager = everyone.get(e.manager_id)
        if manager is None or e.id not in last_ratings or (rng.random() < 0.15 and e.id not in stars):
            continue
        rating = last_ratings[e.id]
        weights = [40, 50, 10] if rating <= 2 else [20, 60, 20] if rating == 3 else [8, 47, 45]
        potentials[e.id] = rng.choices(["low", "medium", "high"], weights=weights)[0]
        if e.id in stars:
            potentials[e.id] = "high"
        db.add(PotentialRating(employee_id=e.id, potential=potentials[e.id], rated_by_id=manager.user_id,
                               rated_by_name=users[manager.user_id].full_name, created_at=ago(rng.randint(20, 60))))

    # ----- Critical positions and successors -----
    def successors_for(title: str, from_titles: list[str], readiness: list[str], reason: str):
        critical_pos = position(title)
        if critical_pos is None:
            return
        cp = CriticalPosition(position_id=critical_pos.id, reason=reason)
        db.add(cp)
        db.flush()
        pool = [e for e in employees if e.position_id in {p.id for p in map(position, from_titles) if p}]
        pool.sort(key=lambda e: (potentials.get(e.id) != "high", -(last_ratings.get(e.id) or 0)))
        for e, ready in zip(pool, readiness):
            db.add(Successor(critical_position_id=cp.id, employee_id=e.id, readiness=ready,
                             nominated_by_name=hr_user.full_name, created_at=ago(rng.randint(5, 40))))

    successors_for("Chief Executive Officer", ["Head of Engineering", "Head of Sales", "Head of Finance"],
                   [Readiness.ONE_TWO_YEARS, Readiness.THREE_PLUS_YEARS], "Single point of leadership")
    successors_for("Head of Engineering", ["Engineering Manager", "Software Architect", "Head of Backend"],
                   [Readiness.NOW, Readiness.ONE_TWO_YEARS], "Owns the technology strategy")
    successors_for("Head of Backend", ["Senior Backend Developer"],
                   [Readiness.ONE_TWO_YEARS, Readiness.THREE_PLUS_YEARS], "Critical for the payments roadmap")
    successors_for("Software Architect", ["Senior Frontend Developer"], [Readiness.THREE_PLUS_YEARS],
                   "Only one architect in the company")
    successors_for("Head of Sales", ["Sales Manager"], [Readiness.NOW, Readiness.ONE_TWO_YEARS],
                   "Key customer relationships")
    db.commit()
    return {"competencies": len(competencies), "assessed_levels": assessed, "reviews": rated,
            "trainings": len(programs), "enrollments": enrollments, "career_paths": paths,
            "potential_ratings": len(potentials),
            "checklists": checklists,
            "applications": db.query(Application).count(), "candidate": DEMO_CANDIDATE[0],
            "past_hires": past_hires}


def _past_recruitment(db: Session, rng, required: dict[int, dict[int, int]], recruiter: User, hr: User,
                      password_hash: str, today: date, demo_emails: set[str]) -> int:
    """Closed requisitions and postings for most hires of the last two years, with the hired application
    (the employee's own account) and rejected applicants at every stage. Two senior employees were
    promoted through internal postings. Gives Module 3 its recruitment history (time to hire, funnel)."""
    utc = timezone.utc
    departments = {d.id: d for d in db.scalars(select(Department))}
    positions = {p.id: p for p in db.scalars(select(Position))}
    people = list(db.scalars(select(Employee)))
    by_id = {e.id: e for e in people}
    users = {u.id: u for u in db.scalars(select(User))}

    def at(day: date, hour: int = 10) -> datetime:
        return datetime(day.year, day.month, day.day, hour, rng.randint(0, 59), tzinfo=utc)

    firsts = [n.split()[0] for n in CANDIDATE_NAMES]
    lasts = [n.split()[1] for n in CANDIDATE_NAMES]
    pool: list[User] = []

    def candidates(count: int, joined: date) -> list[User]:
        while len(pool) < 160:
            first, last = rng.choice(firsts), rng.choice(lasts)
            email = f"{first}.{last}{len(pool) + 1}@mail.com".lower().translate(str.maketrans("çğıöşüİ", "cgiosui"))
            user = User(email=email, full_name=f"{first} {last}", password_hash=password_hash, is_active=True,
                        created_at=at(joined - timedelta(days=5)))
            user.set_roles(["candidate"])
            db.add(user)
            pool.append(user)
        db.flush()
        return rng.sample(pool, count)

    def application(post, user, position_id, stage, applied, until, employee=None) -> None:
        """An application that reached ``stage`` (an open stage before rejection, or hired) by ``until``."""
        bias = 1 if stage in ("offer", HIRED) else 0 if stage == "interview" else -1
        need = required[position_id]
        skills = {c: max(1, min(5, lvl + bias + rng.choice([-1, 0, 0, 1]))) for c, lvl in need.items()
                  if rng.random() > 0.15}
        path = ["applied", "screening", "interview", "offer"]
        steps = path if stage == HIRED else path[:path.index(stage) + 1]
        app = Application(posting_id=post.id, applicant_user_id=user.id, employee_id=employee.id if employee else None,
                          full_name=user.full_name, email=user.email, skills=json.dumps(
                              [{"competency_id": c, "level": lvl} for c, lvl in skills.items()]),
                          match_score=screening.score(skills, need), stage=REJECTED if stage != HIRED else HIRED,
                          created_at=applied, updated_at=until, stage_changed_at=until)
        db.add(app)
        db.flush()
        span = (until - applied) / (len(steps) + 1)
        previous = None
        for i, step in enumerate(steps):
            moment = applied + span * i
            db.add(StageChange(application_id=app.id, from_stage=previous, to_stage=step,
                               changed_by_id=user.id if i == 0 else recruiter.id,
                               changed_by_name=user.full_name if i == 0 else recruiter.full_name,
                               created_at=moment, updated_at=moment))
            previous = step
        note = "Offer accepted" if stage == HIRED else rng.choice(
            ["Skills do not match the role", "Salary expectation too high", "Another candidate was a better fit",
             "Withdrew the application"])
        db.add(StageChange(application_id=app.id, from_stage=previous, to_stage=app.stage, changed_by_id=recruiter.id,
                           changed_by_name=recruiter.full_name, note=note, created_at=until, updated_at=until))

    def opening(position, hires: list[tuple[Employee, date, date]], visibility: str, reason: str, manager) -> None:
        """A closed requisition and posting; ``hires`` holds (employee, applied on, offer accepted on)."""
        first_applied = min(a for _e, a, _h in hires)
        last_hired = max(h for _e, _a, h in hires)
        posted = first_applied - timedelta(days=rng.randint(2, 8))
        decided = posted - timedelta(days=rng.randint(1, 3))
        created = decided - timedelta(days=rng.randint(1, 6))
        requester = users[manager.user_id] if manager else hr
        req = JobRequisition(
            position_id=position.id, position_title=position.title,
            department_name=departments[position.department_id].name, seats=len(hires), filled=len(hires),
            status=RequisitionStatus.CLOSED, reason=reason, hiring_manager_id=manager.id if manager else None,
            requested_by_id=requester.id, requested_by_name=requester.full_name, decided_by_name=hr.full_name,
            decided_at=at(decided, 15), created_at=at(created), updated_at=at(last_hired))
        db.add(req)
        db.flush()
        post = JobPosting(requisition_id=req.id, position_id=position.id, title=position.title,
                          department_name=req.department_name, location=rng.choice(["Ankara", "İstanbul", "Hybrid"]),
                          description=f"Join our {req.department_name} team as {position.title}.",
                          employment_type="Full-time", visibility=visibility, status=PostingStatus.CLOSED,
                          closes_on=last_hired, created_at=at(posted, 9), updated_at=at(last_hired))
        db.add(post)
        db.flush()
        for employee, applied, hired_on in hires:
            application(post, users[employee.user_id], position.id, HIRED, at(applied, 9), at(hired_on, 16),
                        employee if visibility == "internal" else None)
        if visibility == "internal":
            return
        span = max((last_hired - posted).days - 3, 2)
        stages = ["applied", "screening", "interview", "offer"]
        for user in candidates(len(hires) * rng.randint(5, 11), posted):
            applied = posted + timedelta(days=rng.randint(1, span))
            stage = rng.choices(stages, weights=[40, 32, 21, 7])[0]
            until = applied + timedelta(days=rng.randint(3, 6) * (1 + stages.index(stage)))
            until = max(min(until, last_hired + timedelta(days=2)), applied)
            application(post, user, position.id, stage, at(applied, 11), at(until, 17))

    # External hires: hires of the last two years, grouped per position when they start close together.
    hired = sorted((e for e in people if e.manager_id and today - timedelta(days=730) <= e.hire_date < today
                    and e.email not in demo_emails), key=lambda e: e.hire_date)
    groups: list[list[Employee]] = []
    current: dict[int, list[Employee]] = {}
    for e in hired:
        if rng.random() < 0.2:  # hired directly by HR, without a posting
            continue
        group = current.get(e.position_id)
        if group and (e.hire_date - group[0].hire_date).days <= 45 and len(group) < 4:
            group.append(e)
        else:
            current[e.position_id] = group = [e]
            groups.append(group)
    count = 0
    for group in groups:
        position = positions[group[0].position_id]
        low, high = TIME_TO_HIRE.get(departments[position.department_id].code, (20, 40))
        if group[0].hire_date < today - timedelta(days=365):
            low, high = low + 5, high + 12  # hiring was slower a year earlier
        hires = []
        for e in group:
            accepted = e.hire_date - timedelta(days=rng.randint(7, 14))
            hires.append((e, accepted - timedelta(days=rng.randint(low, high)), accepted))
        opening(position, hires, rng.choice(["external", "both", "both"]), rng.choice(
            ["Team growth", "Replacement for a colleague who left", "New project", "Customer demand"]),
            by_id.get(group[0].manager_id))
        count += len(group)

    # Internal promotions: two senior employees moved up through an internal posting.
    seniors = [e for e in people if e.status == EmploymentStatus.ACTIVE and e.email not in demo_emails
               and positions[e.position_id].title.startswith("Senior ") and e.hire_date < today - timedelta(days=500)]
    for e in rng.sample(seniors, min(2, len(seniors))):
        position = positions[e.position_id]
        junior = next((p for p in positions.values() if p.department_id == position.department_id
                       and p.title == position.title.replace("Senior ", "")), None)
        row = db.scalar(select(JobHistory).where(JobHistory.employee_id == e.id, JobHistory.end_date.is_(None)))
        if junior is None or row is None:
            continue
        promoted = today - timedelta(days=rng.randint(60, 300))
        row.position_id, row.end_date = junior.id, promoted - timedelta(days=1)
        db.add(JobHistory(employee_id=e.id, department_id=e.department_id, position_id=position.id,
                          manager_id=e.manager_id, start_date=promoted, reason="Position change"))
        accepted = promoted - timedelta(days=rng.randint(7, 12))
        opening(position, [(e, accepted - timedelta(days=rng.randint(15, 25)), accepted)], "internal",
                "Promotion opportunity for the team", by_id.get(e.manager_id))
        count += 1
    db.flush()
    return count
