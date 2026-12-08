"""Demo data for Module 4 – AI-Powered HR Experience & Process Automation.

Called by ``app/seed.py`` after the data of the other modules exist. It never calls a language model: everything that
a model would write comes from the offline rules, whatever provider is configured (NFR-TST-02).

What it creates:
- Policies (4.2.1, ``policies``): annual leave, sick leave, remote work, expenses, benefits and the code of conduct,
  split into passages for the Copilot. The figures fit the rules in config.yaml (14 and 10 days of leave).
- Workflows (4.2.2, ``workflows``): finished requests (completed, rejected) and running ones, so that every approver
  has something to decide: a system access waits for the manager, a laptop for IT (the administrator), and an internal
  transfer, an escalated monitor and a medical report for HR.
- Recommendations (4.2.3, ``decisions``): memos of the last months that were accepted, decided differently and
  rejected, for the oversight report, and one to decide for HR, for the manager and for the recruiter.
- Surveys and recognition (4.2.4, ``engagement``): two ended surveys (Backend falls after the release; Finance and
  Marketing have too few answers and stay hidden), one that is open, with answers that HR can analyse live after ending
  it, and a draft. Recognition programs: one with winners, one where HR chooses the winners and one open for nominations.

Everything is made with the services of Module 4 and dated back afterwards, except survey answers and nominations of
earlier periods, which the services refuse for good reason; they are written directly, as in the other seed scripts.
"""

import json
import random
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.ai import leave_rules
from app.ai.copilot import policies as policy_service
from app.ai.copilot.schemas import PolicyIn
from app.ai.decisions import service as decision_service
from app.ai.decisions.models import Recommendation
from app.ai.decisions.schemas import DecisionIn, RecommendationIn
from app.ai.engagement import sentiment
from app.ai.engagement import service as engagement_service
from app.ai.engagement.models import (
    Award,
    Campaign,
    Nomination,
    Survey,
    SurveyAnswer,
    SurveyParticipation,
    SurveyResponse,
    random_id,
)
from app.ai.engagement.schemas import QuestionIn, SurveyIn
from app.ai.llm.fake import FakeClient
from app.ai.llm.gateway import LLMGateway
from app.ai.workflows import engine
from app.ai.workflows import service as workflow_service
from app.ai.workflows.definitions import WorkflowCatalog
from app.ai.workflows.extraction import read_sick_note
from app.ai.workflows.models import (
    DocumentStatus,
    InstanceStatus,
    IntakeDocument,
    StepStatus,
    WorkflowInstance,
    WorkflowStep,
)
from app.config import Settings
from app.core_hr.employees.models import Employee, EmploymentStatus
from app.core_hr.leave import service as leave
from app.core_hr.organization.models import Department, Position
from app.database import utcnow
from app.platform.notifications.models import Notification
from app.platform.users.models import User

# ---------- Policies (title, category, text) ----------

POLICIES = [
    ("Annual leave policy", "Leave", """\
## Entitlement
Every employee has 14 working days of paid annual leave per calendar year. Weekends do not count as leave days.

## Requesting leave
Request annual leave in HRM on the Time & leave page or with the HR Copilot, at least two weeks before the first day.
For a single day, three working days are enough. The direct manager decides; if there is no manager, HR decides.
Book travel only after the request is approved.

## Busy periods
In a release month or at the end of a quarter, a manager can ask to move leave. A request is rejected only with a
reason, and the employee can always discuss it with HR.

## Carrying over unused days
Up to 5 unused days can be carried over to the next year and must be used by 31 March. Ask for it with an HR request
before 31 December, because carried-over days are not part of the balance shown in HRM.

## Changing or cancelling leave
A pending request can be cancelled in HRM at any time. To change approved leave, talk to your manager first and then
send an HR request.

## Leave when you leave the company
Unused days of annual leave are paid out with the last salary.
"""),
    ("Sick leave policy", "Leave", """\
## Reporting sick
If you are ill, tell your manager before 10:00 on the first day. You do not have to say what illness you have.

## Medical report
A medical report is needed from the second day of absence. Upload it in HRM under Medical reports within three working
days. The first and last day are read from the report, you check them, and HR compares them with the document.

## Entitlement
Sick leave is paid for up to 10 working days per year. For a longer illness, HR explains the payments of the social
security institution and keeps your job open.

## Who sees the report
Only HR can open a medical report. Your manager sees the dates of the leave request, never the document or the diagnosis.
Uploaded files are deleted after 90 days.

## Illness during annual leave
If you become ill during annual leave and have a medical report, these days are changed to sick leave. Send an HR request.

## Returning to work
After more than 20 working days of sick leave, your manager and HR plan your return with you, for example with shorter
days in the first two weeks.
"""),
    ("Remote work policy", "Working time", """\
## Who can work remotely
Employees can work remotely when their job allows it and the probation period of two months is over. Roles that need to
be on site, such as reception and hardware support, are excluded.

## Days per week
Remote work is possible on up to 3 days per week. Each team agrees on one common office day. Interns work remotely on at
most 1 day per week.

## Core hours
Between 10:00 and 16:00 everyone is reachable by chat and phone. Check in and out in HRM as in the office.

## Equipment
The company provides a laptop, a headset and, on request, a monitor. Start an "Equipment & system access" request on the
Workflows page. Private computers must not be used for customer or personnel data.

## Working from abroad
Working from another country is possible for up to 20 working days per year. It needs the approval of the manager and HR
at least four weeks before, because of tax and social security rules.

## Costs at home
Employees with at least 8 remote days per month receive 750 TRY per month for internet and electricity.
"""),
    ("Travel and expense policy", "Finance", """\
## Business trips
Your manager approves a business trip before anything is booked. Trains and economy class flights are the standard.
Business class is possible only for flights of more than 6 hours and with the approval of an executive.

## Hotels
Hotels are paid up to 4,500 TRY per night in Türkiye and 180 EUR per night abroad.

## Meals
On a business trip, meals are paid up to 900 TRY per day in Türkiye and 60 EUR per day abroad. Alcohol is not paid.

## Private car and taxi
A private car is paid with 9 TRY per kilometre if there is no reasonable train. Taxis are paid between 22:00 and 06:00, with
luggage, or when there is no public transport.

## Claiming expenses
Hand in expenses with receipts to Finance within 30 days after the trip. Claims without a receipt are paid up to 200 TRY.
Approved expenses are paid within 10 working days.

## Entertaining customers
Meals with customers are paid up to 1,500 TRY per person. Write the names of the customers and the reason on the claim.
"""),
    ("Benefits guide", "Compensation", """\
## Meal card
Employees with a meal card receive 3,000 TRY on it every month. You see it as a benefit on your payslip.

## Private health insurance
The company pays a private health insurance for every employee after the probation period. Spouses and children can be
added at the company rate, and the costs are deducted from the salary.

## Private pension
If you pay into the private pension plan, the company adds 3 % of your gross salary. You can join or leave in January and
July.

## Learning budget
Every employee has 15,000 TRY per year for courses, books and conferences, in addition to the trainings in HRM. Your
manager approves it.

## Parental leave
The statutory parental leave applies to every parent. In addition, the company gives 10 paid working days to the parent
who does not take maternity leave.

## Family and bereavement days
There are 3 paid days for your own wedding and 3 paid days after the death of a close family member. Send an HR request.
"""),
    ("Code of conduct", "Compliance", """\
## Respect
We treat each other with respect. Discrimination, harassment and bullying are not accepted, whoever does it.

## Reporting a concern
Talk to your manager or to HR, or write to the independent contact person at Compliance. Reports are confidential, and nobody
may suffer a disadvantage because of an honest report.

## Gifts
Gifts from suppliers or customers may be accepted up to a value of 500 TRY per year and person. Never accept money. Tell
your manager about every invitation to an event.

## Conflicts of interest
Tell HR before you start a second job or if a family member works for a supplier or competitor. A second job must not be with a
competitor and must not affect your work.

## Confidential information
Share customer, personnel and financial data only with people who need it for their work. Do not enter such data in public AI
tools. The HR Copilot in HRM is approved, because personal records are not sent to the language model.

## Social media
You may say where you work. Do not speak for the company without the approval of Marketing, and do not share internal
information.
"""),
]


def policies(db: Session, settings: Settings, hr: User) -> int:
    for title, category, content in POLICIES:
        policy_service.create(db, settings, hr, PolicyIn(title=title, category=category, content=content))
    return len(POLICIES)


# ---------- Helpers ----------

class Company:
    """The people the demo data is about: the demo accounts and, per department, colleagues who are not managers."""

    def __init__(self, db: Session, today: date):
        self.users = {u.id: u for u in db.scalars(select(User))}
        by_email = {u.email: u for u in self.users.values()}
        self.hr, self.manager, self.payroll, self.employee, self.recruiter, self.executive = (
            by_email.get(f"{name}@hrm.demo") for name in ("hr", "manager", "payroll", "employee", "recruiter", "executive"))
        self.code = {d.id: d.code for d in db.scalars(select(Department))}
        self.active = list(db.scalars(select(Employee).where(
            Employee.status == EmploymentStatus.ACTIVE, Employee.hire_date <= today).order_by(Employee.id)))
        self.record = {e.user_id: e for e in self.active}
        self.managers = {e.manager_id for e in self.active}
        self.demo = {u.id for u in self.users.values() if u.email.endswith("@hrm.demo")}

    def colleagues(self, *codes: str) -> list[Employee]:
        return [e for e in self.active if self.code[e.department_id] in codes and e.id not in self.managers
                and e.manager_id and e.user_id not in self.demo]


def _newest_notification(db: Session) -> int:
    return db.scalar(select(func.max(Notification.id))) or 0


def _date_notifications(db: Session, after: int, moment: datetime, read: bool) -> None:
    db.execute(update(Notification).where(Notification.id > after).values(
        created_at=moment, updated_at=moment, is_read=read, read_at=moment if read else None))


# ---------- Workflows (4.2.2) ----------

def _waiting(db: Session, instance_id: int) -> WorkflowStep | None:
    return db.scalar(select(WorkflowStep).where(WorkflowStep.instance_id == instance_id,
                                                WorkflowStep.status == StepStatus.WAITING))


def _decide(db: Session, company: Company, instance_id: int, requester: User, approve: bool, comment: str | None) -> None:
    step = _waiting(db, instance_id)
    if step is None:  # the workflow file was changed and needs fewer decisions
        return
    if step.assignee_user_id:
        decider = company.users[step.assignee_user_id]
    else:  # a role: the demo account if there is one
        people = [u for u in company.users.values()
                  if u.is_active and u.has_any_role(step.assignee_role) and u.id != requester.id]
        decider = min(people, key=lambda u: (u.id not in company.demo, u.id))
    workflow_service.decide(db, decider, step.id, approve, comment)


def _date_workflow(db: Session, instance_id: int, start: datetime, pauses: list[float]) -> datetime:
    """Spread the history over the past: ``pauses`` are the days each decision (or missed deadline) took."""
    moment, waits = start, iter(pauses)
    for step in db.scalars(select(WorkflowStep).where(WorkflowStep.instance_id == instance_id).order_by(WorkflowStep.id)):
        times = {"created_at": moment, "updated_at": moment}
        if step.due_at:
            times["due_at"] = moment + (step.due_at - step.created_at)
        if step.status == StepStatus.WAITING:
            db.execute(update(WorkflowInstance).where(WorkflowInstance.id == instance_id).values(
                wake_at=times.get("due_at")))
        else:
            if step.kind == "approval":
                moment += timedelta(days=next(waits))
            times["finished_at"] = times["updated_at"] = moment
        if step.status == StepStatus.ESCALATED:
            times["due_at"] = moment
        db.execute(update(WorkflowStep).where(WorkflowStep.id == step.id).values(**times))
    instance = update(WorkflowInstance).where(WorkflowInstance.id == instance_id)
    db.execute(instance.values(created_at=start, updated_at=moment, changed_at=moment))
    db.execute(instance.where(WorkflowInstance.finished_at.is_not(None)).values(finished_at=moment))
    return moment


def _finish_story(db: Session, instance_id: int, notifications: int, start: datetime, pauses: list[float]) -> None:
    moment = _date_workflow(db, instance_id, start, pauses)
    status = db.scalar(select(WorkflowInstance.status).where(WorkflowInstance.id == instance_id))
    _date_notifications(db, notifications, moment, read=status != InstanceStatus.RUNNING)
    db.commit()


def workflows(db: Session, settings: Settings, llm: LLMGateway, company: Company, today: date) -> int:
    catalog = WorkflowCatalog(settings.workflows_path)
    now = utcnow()
    created = 0

    def story(requester: User | None, key: str, data: dict, days_ago: float, decisions=(), escalate=False) -> None:
        """One request. ``decisions``: (days it took, approved, comment) for each approval that was given."""
        nonlocal created
        if requester is None or catalog.get(key) is None:
            return
        before = _newest_notification(db)
        instance_id = workflow_service.start(db, catalog, requester, key, data).id
        for _days, approve, comment in decisions:
            _decide(db, company, instance_id, requester, approve, comment)
        pauses = [days for days, _approve, _comment in decisions]
        if escalate:  # the deadline passes: the engine asks the next person itself
            step, instance = _waiting(db, instance_id), db.get(WorkflowInstance, instance_id)
            timeout = step.due_at - step.created_at
            step.due_at = instance.wake_at = now - timedelta(minutes=1)
            db.commit()
            engine.run(db, instance_id)
            pauses.append(timeout / timedelta(days=1))
        _finish_story(db, instance_id, before, now - timedelta(days=days_ago), pauses)
        created += 1

    def equipment(item: str, details: str, reason: str, needed_in: int) -> dict:
        return {"item": item, "details": details, "reason": reason, "needed_by": str(today + timedelta(days=needed_in))}

    def user_of(employee: Employee | None) -> User | None:
        return company.users[employee.user_id] if employee else None

    def nth(people: list[Employee], n: int) -> User | None:
        return user_of(people[n]) if len(people) > n else None

    # ----- Finished -----
    story(company.employee, "equipment_access",
          equipment("Laptop", "ThinkPad T14, 32 GB", "My laptop is five years old and builds take very long.", -14), 34,
          [(0.6, True, "Agreed, the build times cost us more."), (3.2, True, "Handed over, serial number PF-4K7Q2."),
           (0.4, True, "Recorded in the personnel file.")])
    story(company.payroll, "equipment_access",
          equipment("System access", "Bank portal, read-only", "I check the salary payments after each run.", -8), 21,
          [(0.3, True, None), (1.1, True, "Access is active, second factor by phone."), (0.8, True, "Recorded.")])
    story(company.recruiter, "equipment_access",
          equipment("Phone", "Newest model", "For calls with candidates.", -2), 12,
          [(1.4, False, "Your phone is one year old. Please ask again when it no longer gets updates.")])

    # ----- Running: the manager, IT and HR each have something to decide -----
    story(company.employee, "equipment_access",
          equipment("System access", "Production logs of the order service", "I am on call from next month.", 9), 0.4)
    story(nth(company.colleagues("SAL"), 0), "equipment_access",
          equipment("Laptop", "Light model for customer visits", "I visit customers three days a week.", 12), 2,
          [(0.9, True, "Needed for the new region.")])
    story(nth(company.colleagues("OPS"), 1), "equipment_access",
          equipment("Monitor", "27 inch", "I work with two ticket systems side by side.", 5), 3.2, escalate=True)
    _transfer(db, company, today, story, user_of)
    created += _medical_report(db, settings, llm, company, catalog, today, now)
    return created


def _transfer(db: Session, company: Company, today: date, story, user_of) -> None:
    """A frontend developer wants to move to Backend; both managers agreed, HR decides."""
    new_manager = company.record.get(company.manager.id)
    taken = dict(db.execute(select(Employee.position_id, func.count()).where(
        Employee.status == EmploymentStatus.ACTIVE).group_by(Employee.position_id)).all())
    backend = [p for p in db.scalars(select(Position).order_by(Position.id)) if company.code[p.department_id] == "BE"]
    free = next((p for p in backend if p.planned_headcount > taken.get(p.id, 0)), None)
    candidates = company.colleagues("FE")
    if new_manager is None or free is None or not candidates:
        return
    first_day = (today.replace(day=1) + timedelta(days=62)).replace(day=1)  # the month after next
    story(user_of(candidates[-1]), "internal_transfer",
          {"position": free.id, "new_manager": new_manager.id, "start_date": str(first_day),
           "reason": "I have built the interfaces of our services for two years and want to work on them full time."}, 6,
          [(1.5, True, "A loss for us, but the right step."), (2.0, True, "We worked together on the order service. Very welcome.")])


REPORT = """\
Kordon Medical Centre
Medical report

Examination date: {start}
Diagnosis: acute gastroenteritis (A09)
Rest is recommended from {start} to {end} (3 days).
"""


def _medical_report(db: Session, settings: Settings, llm: LLMGateway, company: Company, catalog: WorkflowCatalog,
                    today: date, now: datetime) -> int:
    """A report that was uploaded and checked by its owner; HR compares the dates. Its
    owner has no other leave on these days, so the leave request can be created when HR approves."""
    definition = catalog.get("sick_leave_intake")
    start = today - timedelta(days=today.weekday())  # Monday to Wednesday of this week
    end = start + timedelta(days=2)
    sick = next((t for t in leave.list_types(db, include_inactive=False) if t.code == "SICK"), None)
    person = next((e for e in company.colleagues("QA", "FE") if sick and not leave_rules.problem(
        db, company.users[e.user_id], e, sick.id, start, end)), None)
    if definition is None or person is None:
        return 0
    owner = company.users[person.user_id]
    content = REPORT.format(start=f"{start:%d.%m.%Y}", end=f"{end:%d.%m.%Y}")
    fields, offline = read_sick_note(db, llm, owner, content)
    verified = {"start_date": str(start), "end_date": str(end), "issuer": "Kordon Medical Centre"}
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    key = f"demo-medical-report-{owner.id}.txt"
    (settings.uploads_path / key).write_text(content, encoding="utf-8")

    before = _newest_notification(db)
    values, labels = workflow_service.read_form(db, definition, verified, owner)
    instance = engine.create(db, definition, owner, values, labels, started_by="document.verified", actor=owner)
    moment = now - timedelta(hours=5)
    db.add(IntakeDocument(owner_id=owner.id, owner_name=owner.full_name, kind="sick_note", filename="medical_report.txt",
                          storage_key=key, media_type="text/plain", status=DocumentStatus.VERIFIED,
                          extracted=fields.model_dump_json(), verified=json.dumps(verified), offline=offline,
                          instance_id=instance.id, created_at=moment, updated_at=moment))
    db.commit()
    engine.run(db, instance.id)
    _finish_story(db, instance.id, before, moment, [])
    return 1


# ---------- Decision support (4.2.3) ----------

def decisions(db: Session, settings: Settings, llm: LLMGateway, company: Company) -> int:
    now = utcnow()
    used: set[tuple] = set()
    created = 0

    def memo(user: User | None, context: str, days_ago: float, decision: str | None = None, took: float = 0,
             reason: str | None = None, other_option: bool = False, subjects: list[int] | None = None) -> None:
        """The first subject that gives a memo with enough options."""
        nonlocal created
        if user is None:
            return
        if subjects is None:
            offered = next(c.subjects for c in decision_service.contexts(db, user) if c.context == context)
            subjects = [s.id for s in offered]
        for subject in [s for s in subjects if (context, s) not in used][:4]:
            result = decision_service.create(db, settings, llm, user, RecommendationIn(context=context, subject_id=subject))
            if len(result.options) > int(other_option):
                break
            db.delete(db.get(Recommendation, result.id))
            db.commit()
        else:
            return
        used.add((context, subject))
        times = {"created_at": now - timedelta(days=days_ago), "updated_at": now - timedelta(days=days_ago)}
        if decision:
            decision_service.decide(db, settings, user, result.id,
                                    DecisionIn(decision=decision, option=2 if other_option else None, reason=reason))
            times["decided_at"] = times["updated_at"] = now - timedelta(days=days_ago - took)
        db.execute(update(Recommendation).where(Recommendation.id == result.id).values(**times))
        db.commit()
        created += 1

    people = [e.id for e in company.colleagues("SAL", "FE", "MKT")]
    memo(company.recruiter, "recruitment", 48, "accepted", 2.5)
    memo(company.recruiter, "recruitment", 3)
    memo(company.hr, "mobility", 75, "overridden", 6, "The second person asked for this step in the last review and can "
         "start earlier.", other_option=True)
    memo(company.hr, "mobility", 1.2)
    memo(company.hr, "development", 33, "accepted", 1, subjects=people)
    memo(company.hr, "development", 26, "rejected", 4, "The person starts parental leave soon. We plan this again "
         "afterwards.", subjects=people)
    memo(company.manager, "development", 19, "accepted", 0.5)
    memo(company.manager, "development", 0.8)
    memo(company.manager, "mobility", 60, "overridden", 9, "We first hire from outside: the team cannot release anyone before "
         "the release.")
    return created


# ---------- Surveys (4.2.4) ----------

QUESTIONS = [("likert", "I enjoy my work."), ("likert", "My workload is manageable."),
             ("likert", "My manager supports me."), ("likert", "I am recognised for good work."),
             ("enps", "How likely are you to recommend our company as a place to work?"),
             ("text", "What should we change or keep?")]

# Average answer (1–5) to the four statements in the older and in the newer survey.
MOOD = {"BE": ([4.0, 3.5, 4.1, 3.5], [3.3, 2.1, 3.9, 2.9]), "SAL": ([3.2, 3.1, 3.1, 2.8], [3.3, 3.0, 3.3, 3.2]),
        "OPS": ([3.4, 3.0, 3.6, 3.2], [3.6, 3.2, 3.7, 3.4]), "FE": ([4.0, 3.8, 4.2, 3.7], [4.1, 3.7, 4.2, 3.9])}
OTHER_MOOD = ([3.8, 3.6, 3.9, 3.5], [3.9, 3.6, 4.0, 3.7])
TURNOUT = {"BE": 0.78, "FE": 0.74, "QA": 0.8, "ENG": 0.75, "SAL": 0.46, "OPS": 0.52, "HR": 0.85}
TOO_FEW = {"FIN": 3, "MKT": 4}  # fewer than five answers: these departments stay hidden

COMMENTS = {
    "BE": ["Too much overtime since the release, people are exhausted.", "The deadlines are unrealistic and the stress is high.",
           "We are understaffed and always busy.", "My manager is supportive, please keep that.",
           "Great colleagues, but the overtime has to stop."],
    "SAL": ["The bonus rules are unclear.", "My salary is low compared to other companies.",
            "Good training for new colleagues.", "The commission plan feels unfair.", "I like my team."],
    "OPS": ["The ticket system is slow and outdated.", "Our shift schedule is better than last year.",
            "The office is noisy.", "Friendly team and a fair manager."],
    "FE": ["I love the flexible remote days.", "Great atmosphere in the team.", "More feedback on our designs would be good.",
           "Interesting courses, please keep the learning budget."],
}
OTHER_COMMENTS = ["I enjoy working with my team.", "The hybrid model is great, please keep it.", "Meetings are often too long.",
                  "Information about changes comes too late, communication is poor.", "I feel valued here.",
                  "Career steps are unclear to me."]


def _respond(db: Session, rng: random.Random, company: Company, survey: Survey, newer: int, ended: bool,
             turnout: float = 1.0) -> int:
    """Answers as ``service.submit`` stores them: a group, no person, and the same time on every row."""
    groups = json.loads(survey.groups)
    same = {"created_at": survey.published_at, "updated_at": survey.published_at}
    people: dict[str, list[Employee]] = {}
    for e in company.active:
        if str(e.department_id) in groups and e.user_id not in company.demo:
            people.setdefault(company.code[e.department_id], []).append(e)
    responses, answers, participations = [], [], []
    for code, members in people.items():
        count = round(len(members) * TURNOUT.get(code, 0.6) * turnout)
        if ended and code in TOO_FEW:
            count = min(TOO_FEW[code], len(members))
        moods, comments = MOOD.get(code, OTHER_MOOD)[newer], COMMENTS.get(code, OTHER_COMMENTS)
        for person in rng.sample(members, min(count, len(members))):
            response_id = random_id()
            responses.append({"id": response_id, "survey_id": survey.id,
                              "department_id": groups[str(person.department_id)], **same})
            if not ended:
                participations.append({"survey_id": survey.id, "user_id": person.user_id, **same})
            personal, moods_iter = rng.gauss(0, 0.5), iter(moods)
            for q in survey.questions:
                row = {"id": random_id(), "response_id": response_id, "question_id": q.id, "value": None, "text": None,
                       "sentiment": None, "topics": None, **same}
                if q.kind == "likert":
                    row["value"] = min(5, max(1, round(next(moods_iter) + personal + rng.gauss(0, 0.6))))
                elif q.kind == "enps":
                    row["value"] = min(10, max(0, round(2.1 * (sum(moods) / len(moods) + personal) + rng.gauss(0, 1.2))))
                elif rng.random() > 0.45:
                    continue  # comments are optional
                elif ended:  # already analysed: the text is gone, its sentiment and topics stay
                    tag = sentiment.by_words(0, rng.choice(comments))
                    row["sentiment"], row["topics"] = tag.sentiment, ",".join(tag.topics)
                else:
                    row["text"] = rng.choice(comments)
                answers.append(row)
    rng.shuffle(responses)
    rng.shuffle(answers)
    for model, rows in ((SurveyResponse, responses), (SurveyAnswer, answers), (SurveyParticipation, participations)):
        for i in range(0, len(rows), 5000):
            db.execute(insert(model), rows[i:i + 5000])
    return len(responses)


def surveys(db: Session, settings: Settings, company: Company, rng: random.Random, today: date) -> dict:
    now = utcnow()
    questions = [QuestionIn(kind=kind, text=text) for kind, text in QUESTIONS]
    answers = 0

    def survey(title: str, description: str, ends_in: int) -> int:
        return engagement_service.create(db, company.hr, SurveyIn(
            title=title, description=description, ends_on=max(today, today + timedelta(days=ends_in)), questions=questions)).id

    def publish(survey_id: int, days_ago: int, newer: int, ends_in: int, turnout: float = 1.0) -> None:
        nonlocal answers
        before = _newest_notification(db)
        engagement_service.publish(db, settings, company.hr, survey_id)
        ended = ends_in < 0
        item = db.get(Survey, survey_id)
        item.published_at, item.ends_on, item.lexicon_used = now - timedelta(days=days_ago), today + timedelta(days=ends_in), ended
        item.created_at = item.published_at - timedelta(days=1)
        db.flush()
        _date_notifications(db, before, item.published_at, read=ended)
        answers += _respond(db, rng, company, item, newer, ended, turnout)
        db.commit()

    def title(days: int) -> str:
        return f"Pulse survey {today + timedelta(days=days):%B %Y}"

    introduction = "Six short questions about your work. It takes three minutes, and your answers are anonymous."
    publish(survey(title(-180), introduction, 0), 190, 0, -180)
    publish(survey(title(-25), introduction, 0), 35, 1, -25)
    publish(survey("How is your team doing?", "A short check before the new year planning. Your answers are anonymous.", 9),
            4, 1, 9, turnout=0.6)
    survey("Office and remote work", "Not published yet: HR is still working on the questions.", 30)
    return {"surveys": 4, "survey_answers": answers}


# ---------- Recognition programs (4.2.4) ----------

CATEGORIES = ["Teamwork", "Innovation", "Customer focus"]
NOMINATIONS = {
    "Teamwork": ["Stayed calm in the release week and helped two other teams.",
                 "Takes time for every new colleague and explains things patiently.",
                 "Organised the handover so well that nobody missed anything."],
    "Innovation": ["Automated the weekly report and saved all of us an afternoon.",
                   "Had the idea for the new checklist that cut our errors in half."],
    "Customer focus": ["Solved a customer's problem late on a Friday and called back on Monday.",
                       "Customers ask for this person by name."],
}


def recognition(db: Session, company: Company, rng: random.Random, today: date) -> dict:
    """Finished with winners, waiting for the selection, and open for nominations."""
    colleagues = [e for e in company.colleagues("BE", "FE", "QA", "SAL", "OPS", "MKT", "FIN")]
    star = company.record.get(company.employee.id)
    if star is None or len(colleagues) < 12:
        return {"nominations": 0, "awards": 0}
    nominations = awards = 0

    def at(days_ago: float) -> datetime:
        return datetime.combine(today, time(9), timezone.utc) - timedelta(days=days_ago)

    def campaign(title: str, description: str, first: int, last: int, announced: int | None = None) -> Campaign:
        item = Campaign(title=title, description=description, categories=json.dumps(CATEGORIES),
                        starts_on=today - timedelta(days=first), ends_on=today - timedelta(days=last),
                        created_by_name=company.hr.full_name, announced_at=at(announced) if announced else None,
                        created_at=at(first + 3), updated_at=at(announced or first + 3))
        db.add(item)
        db.flush()
        return item

    def nominate(item: Campaign, category: str, employee: Employee, reasons: list[str], days_ago: int) -> None:
        nonlocal nominations
        taken = set(db.scalars(select(Nomination.nominator_id).where(
            Nomination.campaign_id == item.id, Nomination.category == category)))
        others = [e for e in colleagues if e.id != employee.id and e.user_id not in taken]
        for reason, person in zip(reasons, rng.sample(others, len(reasons)), strict=True):
            moment = at(days_ago + rng.random() * 5)
            db.add(Nomination(campaign_id=item.id, category=category, employee_id=employee.id, nominator_id=person.user_id,
                              nominator_name=company.users[person.user_id].full_name, reason=reason, created_at=moment,
                              updated_at=moment))
            nominations += 1
        db.flush()

    people = rng.sample(colleagues, 8)
    done = campaign("Colleagues of the summer", "Who made the summer better for all of us?", 130, 110, announced=104)
    winners = [("Teamwork", star, "Was there for two other teams in the busiest week of the year."),
               ("Innovation", people[0], "Gave us back an afternoon every week with a small, clever automation."),
               ("Customer focus", people[1], "Our customers feel that their problems are in good hands.")]
    for category, winner, citation in winners:
        nominate(done, category, winner, NOMINATIONS[category][:2], 112)
        db.add(Award(campaign_id=done.id, category=category, employee_id=winner.id, citation=citation, created_at=at(104),
                     updated_at=at(104)))
        awards += 1
    nominate(done, "Teamwork", people[2], NOMINATIONS["Teamwork"][2:], 112)

    selection = campaign("Colleagues of the autumn", "The nominations are closed; HR chooses the winners.", 24, 1)
    for category, nominees in (("Teamwork", people[3:5]), ("Innovation", people[5:7]), ("Customer focus", people[7:])):
        for i, nominee in enumerate(nominees):
            nominate(selection, category, nominee, NOMINATIONS[category][i:i + 2] if i == 0 else NOMINATIONS[category][-1:], 3)

    campaign("Thank you, team!", "Nominate a colleague you want to thank at the end of the year.", 2, -16)
    db.commit()
    return {"campaigns": 3, "nominations": nominations, "awards": awards}


# ---------- Everything ----------

def populate(db: Session, settings: Settings, today: date, seed: int = 411) -> dict:
    """Own random numbers, so the data of the other modules does not depend on this module."""
    rng = random.Random(seed + 4)
    company = Company(db, today)
    if None in (company.hr, company.manager, company.employee):
        return {}
    llm = LLMGateway(settings.ai.llm, FakeClient())  # never the configured provider
    result = {"policies": policies(db, settings, company.hr),
              "workflows": workflows(db, settings, llm, company, today),
              "recommendations": decisions(db, settings, llm, company)}
    result |= surveys(db, settings, company, rng, today)
    result |= recognition(db, company, rng, today)
    return result
