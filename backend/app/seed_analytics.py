"""Demo data for Module 3 – People Analytics & Workforce Intelligence.

Called by ``app/seed.py`` after the Core HR and talent data exist. Like the other seed
scripts it writes the tables directly.

What it creates:
- Monthly revenue for the two years before last month, so the dashboard can show revenue per
  employee and the labor cost share of revenue (FR-ANL-07). Revenue per employee grows about
  0.6 % a month and is strongest in the fourth quarter. Last month is left empty on purpose: in
  the demo an executive enters it and the dashboard updates.
- Workforce plans (3.2.2, FR-ANL-09): last year's plan (archived), this year's plan approved by
  the CEO (moderate growth, a 20 % raise in January, headcount targets for Backend, Sales and
  Operations) and a more ambitious growth draft prepared by HR that an executive can approve.
- People who have signed and start next month (two in Backend, one in Sales) and a Sales
  representative who has resigned and leaves at the end of next month, so the forecast has
  committed hires and a known exit (FR-ANL-10).
- Attrition prediction (3.2.3, ``retention``): two model runs trained by HR, one as of the first day of
  last month (archived, so risks have a "before") and one as of today, and retention actions for some
  people at high risk: planned, overdue, done and cancelled. The senior backend developer of the
  retention story (see ``seed.py``) has no action yet: in the demo the manager plans one.
- Skills intelligence (3.2.4, ``skills``): strategic skill targets (Cloud & DevOps behind, React in Frontend on
  track thanks to approved trainings, Negotiation in Sales behind, Leadership met), approved enrollments that
  count as "in training", a role suggestion made by HR, people hired in the last weeks who are not assessed
  yet and some assessments older than a year. The levels themselves are shaped in ``seed_talent``.
- Scenario analysis (3.2.5, ``scenarios``): four workforce scenarios on top of the approved plan, one in every
  state of the decision: *Backend capacity relief* (submitted by HR, waiting for the CEO: three developers,
  pay closer to peers and a cloud training against the overtime of the 3.2.3 story), *Sales retention
  package* (a draft), *Operations automation* (accepted, ready to become a workforce plan) and *Cost
  containment* (rejected with the CEO's reason).
"""

import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.attrition import service as attrition
from app.analytics.attrition.models import ActionStatus, AttritionModelRun, AttritionScore, RetentionAction, RunStatus
from app.analytics.business.models import BusinessFigure
from app.analytics.dashboard.kpis import Timeline, bounds, last_months
from app.analytics.planning.forecast import next_months
from app.analytics.planning.models import PlanStatus, PlanTarget, WorkforcePlan
from app.analytics.scenarios.models import Scenario, ScenarioChange, ScenarioStatus
from app.analytics.skills import matching
from app.analytics.skills.models import RoleSuggestion, SkillTarget
from app.config import Settings
from app.core_hr.employees.models import Contract, Employee, EmploymentStatus, JobHistory
from app.core_hr.organization.models import Department, Position
from app.errors import ValidationFailed
from app.platform.users.models import User
from app.talent.competencies.models import Competency, EmployeeCompetency, PositionCompetency
from app.talent.learning.models import Enrollment, EnrollmentStatus, TrainingProgram

REVENUE_PER_EMPLOYEE = 205_000  # a month, two years ago
GROWTH = 1.006
SEASON = {1: 0.92, 2: 0.95, 3: 1.02, 4: 0.98, 5: 1.0, 6: 1.04, 7: 0.94, 8: 0.93, 9: 1.03, 10: 1.05, 11: 1.08,
          12: 1.15}

# (first name, last name, department code, job title, monthly salary)
SIGNED = [("Arda", "Güler", "BE", "Backend Developer", "62000.00"),
          ("Nil", "Karaca", "BE", "Junior Backend Developer", "41000.00"),
          ("Oğuz", "Tunç", "SAL", "Account Executive", "58000.00")]


def populate(db: Session, rng, today: date, months: int = 24, password_hash: str | None = None) -> dict:
    timeline = Timeline(db.scalars(select(Employee)))
    history = last_months(today, months)[:-1]  # last month stays empty for the demo
    for i, (year, month) in enumerate(history):
        first, last = bounds((year, month))
        average = (timeline.headcount(first - timedelta(days=1)) + timeline.headcount(last)) / 2
        per_employee = REVENUE_PER_EMPLOYEE * GROWTH ** i * SEASON[month] * rng.uniform(0.97, 1.03)
        db.add(BusinessFigure(year=year, month=month, revenue=Decimal(round(average * per_employee, -3)),
                              note="Imported from the finance system", updated_by_name="Finance import"))
    db.flush()
    signed, resigned = _committed_changes(db, rng, today, password_hash) if password_hash else (0, 0)
    plans = _plans(db, today)
    db.commit()
    return {"business_figures": len(history), "workforce_plans": plans, "signed_hires": signed,
            "resignations": resigned}


def _department(db: Session, code: str) -> Department:
    return db.scalar(select(Department).where(Department.code == code))


def _active_in(db: Session, code: str) -> int:
    department = _department(db, code)
    return len(list(db.scalars(select(Employee.id).where(Employee.department_id == department.id,
                                                         Employee.status == EmploymentStatus.ACTIVE,
                                                         Employee.hire_date <= date.today()))))


def _committed_changes(db: Session, rng, today: date, password_hash: str) -> tuple[int, int]:
    """Signed hires who start next month and one resignation that takes effect at the end of next month."""
    start = date(*next_months(today, 2)[1], 1)
    while start.weekday() >= 5:
        start += timedelta(days=1)
    signed = 0
    for first, last, code, title, salary in SIGNED:
        department = _department(db, code)
        position = db.scalar(select(Position).where(Position.department_id == department.id, Position.title == title))
        head = db.scalar(select(Employee).join(Position, Employee.position_id == Position.id).where(
            Employee.department_id == department.id, Position.title.startswith("Head of")))
        email = f"{first}.{last}@company.com".lower().translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU"))
        if position is None or db.scalar(select(User).where(User.email == email)):
            continue
        position.planned_headcount += 1  # the requisition that brought them in added the seat
        user = User(email=email, full_name=f"{first} {last}", password_hash=password_hash, is_active=True)
        user.set_roles(["employee"])
        db.add(user)
        db.flush()
        employee = Employee(user_id=user.id, first_name=first, last_name=last, email=email, hire_date=start,
                            department_id=department.id, position_id=position.id,
                            manager_id=head.id if head else None,
                            birth_date=start - timedelta(days=rng.randint(24 * 365, 34 * 365)))
        db.add(employee)
        db.flush()
        employee.employee_no = f"E{employee.id:05d}"
        db.add(Contract(employee_id=employee.id, contract_type="permanent", start_date=start, salary=salary))
        db.add(JobHistory(employee_id=employee.id, department_id=department.id, position_id=position.id,
                          manager_id=employee.manager_id, start_date=start, reason="Hired"))
        signed += 1

    # A Sales representative has handed in their notice: they leave at the end of next month.
    leaving_on = bounds(next_months(today, 2)[1])[1]
    sales = _department(db, "SAL")
    leaver = db.scalar(select(Employee).join(Position, Employee.position_id == Position.id).where(
        Employee.department_id == sales.id, Employee.status == EmploymentStatus.ACTIVE,
        Position.title == "Sales Representative", Employee.hire_date < today - timedelta(days=400),
    ).order_by(Employee.id))
    if leaver is not None:
        leaver.status, leaver.termination_date = EmploymentStatus.TERMINATED, leaving_on
        leaver.termination_reason = "Better offer elsewhere"
        for model in (Contract, JobHistory):  # end the open contract and job history on the last day
            for row in db.scalars(select(model).where(model.employee_id == leaver.id, model.end_date.is_(None))):
                row.end_date = leaving_on
    db.flush()
    return signed, int(leaver is not None)


def _plans(db: Session, today: date) -> int:
    executive = db.scalar(select(User).where(User.email == "executive@hrm.demo"))
    hr = db.scalar(select(User).where(User.email == "hr@hrm.demo"))
    ceo, people = (executive.full_name if executive else "CEO"), (hr.full_name if hr else "HR")
    now = datetime.now(timezone.utc)
    year = today.year + 1 if today.month >= 10 else today.year
    current = {code: _active_in(db, code) for code in ("BE", "FE", "SAL", "OPS")}

    def plan(name, status, growth, productivity, increase, note, targets, created_days_ago, approved_days_ago=None,
             author=people):
        p = WorkforcePlan(name=name, status=status, horizon_months=12, revenue_growth_pct=growth,
                          productivity_change_pct=productivity, salary_increase_pct=increase, salary_increase_month=1,
                          note=note, created_by_name=author, created_at=now - timedelta(days=created_days_ago),
                          updated_at=now - timedelta(days=approved_days_ago or created_days_ago))
        if approved_days_ago is not None:
            p.approved_by_name, p.approved_at = ceo, now - timedelta(days=approved_days_ago)
        p.targets = [PlanTarget(department_id=_department(db, code).id, headcount=headcount)
                     for code, headcount in targets.items()]
        db.add(p)

    plan(f"Workforce plan {year - 1}", PlanStatus.ARCHIVED, 10, 5, 25,
         "Last year's plan: steady growth, inflation-linked raise in January.", {}, 400, 380)
    plan(f"Workforce plan {year}", PlanStatus.APPROVED, 12, 5, 20,
         "Board objectives: 12 % revenue growth with 5 % better productivity. Backend grows for the new "
         "product line, Sales returns to full strength, Operations shrinks slightly through automation.",
         {"BE": current["BE"] + 4, "SAL": current["SAL"] + 6, "OPS": max(current["OPS"] - 3, 0)}, 30, 21, author=ceo)
    plan(f"Growth scenario {year}", PlanStatus.DRAFT, 20, 5, 20,
         "HR proposal if the enterprise deal closes: faster growth, a larger Engineering team and more sales "
         "capacity. Waiting for the executives.",
         {"BE": current["BE"] + 8, "FE": current["FE"] + 4, "SAL": current["SAL"] + 10}, 6)
    db.flush()
    return 3


def retention(db: Session, settings: Settings, today: date, star_id: int | None) -> dict:
    """Model runs and retention actions for the attrition page (3.2.3)."""
    hr = db.scalar(select(User).where(User.email == "hr@hrm.demo"))
    if hr is None:
        return {"attrition_runs": 0, "retention_actions": 0}
    last_month = date(*last_months(today, 1)[0], 1)
    try:
        attrition.train(db, settings, hr, as_of=last_month, notify=False)
        attrition.train(db, settings, hr, as_of=today)
    except ValidationFailed:
        db.rollback()
        return {"attrition_runs": 0, "retention_actions": 0}
    now = datetime.now(timezone.utc)
    # The earlier run was trained a month ago.
    for run in db.scalars(select(AttritionModelRun).where(AttritionModelRun.status == RunStatus.ARCHIVED)):
        run.created_at = run.updated_at = datetime.combine(run.as_of, datetime.min.time(), timezone.utc)
    active = db.scalar(select(AttritionModelRun).where(AttritionModelRun.status == RunStatus.ACTIVE))
    scores = sorted(db.scalars(select(AttritionScore).where(AttritionScore.run_id == active.id)),
                    key=lambda s: -s.probability)
    manager = db.scalar(select(User).where(User.email == "manager@hrm.demo"))
    people = {e.id: e for e in db.scalars(select(Employee).where(Employee.id.in_([s.employee_id for s in scores])))}
    candidates = [s for s in scores if s.level == "high" and s.employee_id != star_id
                  and people[s.employee_id].manager_id is not None
                  and people[s.employee_id].user_id not in {hr.id, manager.id if manager else None}]
    plans = [  # (action type, days until due, status, note, outcome, created days ago)
        ("compensation", -6, ActionStatus.PLANNED, "Compare with the market data from the salary survey.", None, 20),
        ("stay_interview", 9, ActionStatus.PLANNED, "Ask about the new territory and the commission plan.", None, 3),
        ("workload", -25, ActionStatus.DONE, "Overtime has been high since the summer.",
         "Two accounts moved to a new colleague; overtime is back to normal.", 45),
        ("career", 20, ActionStatus.PLANNED, "Discuss the team lead path and a leadership training.", None, 5),
        ("flexibility", -15, ActionStatus.CANCELLED, "Offer two remote days a week.",
         "Not needed: the employee prefers the office.", 30),
    ]
    count = 0
    for score, (kind, due_in, status, note, outcome, created_ago) in zip(candidates, plans):
        created = now - timedelta(days=created_ago)
        db.add(RetentionAction(employee_id=score.employee_id, action_type=kind, note=note,
                               due_date=today + timedelta(days=due_in), status=status, risk=score.probability,
                               created_by_id=hr.id, created_by_name=hr.full_name, created_at=created,
                               updated_at=created, outcome=outcome,
                               completed_at=None if status == ActionStatus.PLANNED else now - timedelta(days=2)))
        count += 1
    db.commit()
    return {"attrition_runs": 2, "retention_actions": count,
            "high_risk": sum(1 for s in scores if s.level == "high")}


def skills(db: Session, today: date, seed: int = 411) -> dict:
    """Skill targets, enrollments in progress, a role suggestion and the age of assessments (3.2.4)."""
    rng = random.Random(seed * 5 + 1)  # own stream: the other demo data stays the same
    names = {c.name: c.id for c in db.scalars(select(Competency))}
    if not names:
        return {"skill_targets": 0, "role_suggestions": 0}
    hr = db.scalar(select(User).where(User.email == "hr@hrm.demo"))
    executive = db.scalar(select(User).where(User.email == "executive@hrm.demo"))
    now = datetime.now(timezone.utc)
    active = list(db.scalars(select(Employee).where(Employee.status == EmploymentStatus.ACTIVE,
                                                    Employee.hire_date <= today).order_by(Employee.id)))
    code_of = {d.id: d.code for d in db.scalars(select(Department))}
    title_of = {p.id: p.title for p in db.scalars(select(Position))}
    rows = list(db.scalars(select(EmployeeCompetency)))
    levels: dict[int, dict[int, EmployeeCompetency]] = {}
    for r in rows:
        levels.setdefault(r.employee_id, {})[r.competency_id] = r

    def level(e, name) -> int:
        row = levels.get(e.id, {}).get(names[name])
        return row.level if row else 0

    # People who joined in the last ten weeks have not been assessed yet; some older assessments are out of date.
    unassessed = 0
    for e in active:
        if (today - e.hire_date).days < 75 and e.id in levels:
            for row in levels.pop(e.id).values():
                db.delete(row)
            unassessed += 1
    for e in active:
        if e.id in levels and (today - e.hire_date).days > 900 and rng.random() < 0.09:
            stamp = now - timedelta(days=rng.randint(400, 620))
            for row in levels[e.id].values():
                row.created_at = row.updated_at = stamp

    # Enrollments in progress: they count toward the targets as "in training".
    programs = {p.title: p for p in db.scalars(select(TrainingProgram))}
    taken = {(x.program_id, x.employee_id) for x in db.scalars(select(Enrollment))}
    managers = {e.id: e for e in active}
    users = {u.id: u.full_name for u in db.scalars(select(User))}

    def enroll(title, people, count):
        program = programs.get(title)
        added = 0
        for e in people:
            if added >= count or program is None or (program.id, e.id) in taken:
                continue
            boss = managers.get(e.manager_id)
            db.add(Enrollment(program_id=program.id, employee_id=e.id, employee_name=f"{e.first_name} {e.last_name}",
                              status=EnrollmentStatus.APPROVED, created_at=now - timedelta(days=rng.randint(4, 20)),
                              decided_by_name=users.get(boss.user_id) if boss else "HR",
                              decided_at=now - timedelta(days=rng.randint(1, 3))))
            taken.add((program.id, e.id))
            added += 1
        return added

    engineers = [e for e in active if code_of[e.department_id] in ("ENG", "BE") and 0 < level(e, "Cloud & DevOps") < 3]
    frontend = [e for e in active if code_of[e.department_id] == "FE" and level(e, "React") == 3]
    sellers = [e for e in active if code_of[e.department_id] == "SAL" and 0 < level(e, "Negotiation") < 4]
    enroll("Cloud & DevOps foundations", engineers, 3)
    in_react = enroll("React in depth", frontend, 3)
    enroll("Negotiation skills", sellers, 2)
    db.flush()

    # Strategic skill targets, set by the CEO and HR.
    def count(name, minimum, codes=None):
        return sum(1 for e in active if level(e, name) >= minimum and (codes is None or code_of[e.department_id] in codes))

    departments = {d.code: d.id for d in db.scalars(select(Department))}
    quarter_end = bounds(next_months(today, 4)[3])[1]  # the end of the month three months from now
    targets = [
        ("Cloud & DevOps", 3, count("Cloud & DevOps", 3) + 12, quarter_end, None, executive,
         "The new product runs on our own cloud platform: every Engineering team needs people who can run it."),
        ("React", 4, count("React", 4, ["FE"]) + max(1, in_react - 1), today + timedelta(days=180), "FE", hr,
         "The design system rewrite needs advanced React in the Frontend team."),
        ("Negotiation", 4, max(12, count("Negotiation", 4, ["SAL"]) + 6), today + timedelta(days=150), "SAL", executive,
         "Enterprise deals need experienced negotiators; the new sales staff are still learning."),
        ("Leadership", 3, max(1, count("Leadership", 3) - 6), today + timedelta(days=240), None, hr,
         "Enough people ready to lead a team as the company grows."),
    ]
    for name, minimum, needed, due, code, author, note in targets:
        db.add(SkillTarget(competency_id=names[name], level=minimum, people_needed=needed, due_date=due,
                           department_id=departments[code] if code else None, note=note,
                           created_by_name=author.full_name if author else "HR",
                           created_at=now - timedelta(days=rng.randint(10, 40))))

    # HR suggested the Sales Manager role to the Account Executive who fits it best.
    suggestions = 0
    manager_position = db.scalar(select(Position).where(Position.title == "Sales Manager"))
    if manager_position is not None and hr is not None:
        required = {r.competency_id: r.required_level for r in db.scalars(
            select(PositionCompetency).where(PositionCompetency.position_id == manager_position.id))}
        pool = [e for e in active if title_of[e.position_id] == "Account Executive" and e.id in levels
                and not e.termination_date]
        best = max(pool, key=lambda e: matching.fit(required, {c: r.level for c, r in levels[e.id].items()}).readiness,
                   default=None)
        if best is not None:
            readiness = matching.fit(required, {c: r.level for c, r in levels[best.id].items()}).readiness
            db.add(RoleSuggestion(employee_id=best.id, position_id=manager_position.id, readiness=readiness,
                                  note="Strong results this year; ready to lead the new enterprise team.",
                                  created_by_id=hr.id, created_by_name=hr.full_name,
                                  created_at=now - timedelta(days=20)))
            suggestions = 1
    db.commit()
    return {"skill_targets": len(targets), "role_suggestions": suggestions, "unassessed": unassessed}


def scenarios(db: Session, today: date) -> dict:
    """Workforce scenarios in every state of the decision (3.2.5)."""
    hr = db.scalar(select(User).where(User.email == "hr@hrm.demo"))
    executive = db.scalar(select(User).where(User.email == "executive@hrm.demo"))
    if hr is None or executive is None:
        return {"scenarios": 0}
    now = datetime.now(timezone.utc)
    month = [f"{y}-{m:02d}" for y, m in next_months(today, 12)]
    department = {d.code: d.id for d in db.scalars(select(Department))}
    position = {p.title: p.id for p in db.scalars(select(Position))}
    competency = {c.name: c.id for c in db.scalars(select(Competency))}

    def scenario(name, status, author, description, changes, created_days_ago, salary=None, submitted_days_ago=None,
                 decided_days_ago=None, note=None):
        s = Scenario(name=name, status=status, description=description, horizon_months=12, salary_increase_pct=salary,
                     created_by_id=author.id, created_by_name=author.full_name,
                     created_at=now - timedelta(days=created_days_ago),
                     updated_at=now - timedelta(days=submitted_days_ago or created_days_ago))
        if submitted_days_ago is not None:
            s.submitted_at, s.submitted_by_name = now - timedelta(days=submitted_days_ago), author.full_name
        if decided_days_ago is not None:
            s.decided_at, s.decided_by_name = now - timedelta(days=decided_days_ago), executive.full_name
            s.decision_note = note
            s.updated_at = s.decided_at
        s.changes = [ScenarioChange(position=i, **c) for i, c in enumerate(changes)]
        db.add(s)

    scenario(
        "Backend capacity relief", ScenarioStatus.SUBMITTED, hr,
        "Backend overtime has been far above target since the release and the senior developers carry it; the "
        "attrition model rates several of them at high risk. Three more developers, pay brought closer to peers "
        "and a cloud training for the platform work.",
        [dict(kind="hire", department_id=department["BE"], position_id=position.get("Backend Developer"), people=3,
              start_month=month[2], note="Two for the platform team, one for the product line"),
         dict(kind="pay_equity", department_id=department["BE"], percent=5, start_month=month[1],
              note="Nobody more than 5 % below the median of the same position"),
         dict(kind="training", department_id=department["ENG"], competency_id=competency.get("Cloud & DevOps"),
              level=4, people=10, start_month=month[2], note="Cloud & DevOps foundations and the advanced track")],
        12, submitted_days_ago=2)
    scenario(
        "Sales retention package", ScenarioStatus.DRAFT, hr,
        "Sales loses more than a third of its people a year. A package of pay adjustments, stay interviews with a "
        "new commission plan and negotiation training for the newer staff.",
        [dict(kind="pay_equity", department_id=department["SAL"], percent=5, start_month=month[1]),
         dict(kind="retention", department_id=department["SAL"], percent=-20, amount=25000, start_month=month[1],
              note="Stay interviews, mentoring and the new commission plan"),
         dict(kind="bonus", department_id=department["SAL"], amount=10000, start_month=month[3],
              note="Retention bonus after the first quarter"),
         dict(kind="training", department_id=department["SAL"], competency_id=competency.get("Negotiation"), level=4,
              people=8, start_month=month[2])],
        5)
    scenario(
        "Operations automation", ScenarioStatus.ACCEPTED, hr,
        "Ticket automation takes over routine support work. Operations shrinks by not replacing leavers, the "
        "customer success team moves to Sales, and Operations stops hiring until the automation is live.",
        [dict(kind="reduce", department_id=department["OPS"], people=6, mode="attrition", start_month=month[1],
              note="Routine tickets are automated"),
         dict(kind="transfer", department_id=department["OPS"], target_department_id=department["SAL"], people=3,
              start_month=month[3], note="Customer success joins Sales"),
         dict(kind="freeze", department_id=department["OPS"], start_month=month[1], end_month=month[4])],
        40, submitted_days_ago=30, decided_days_ago=24,
        note="Accepted: go ahead with the automation, but keep the support response times on the HR dashboard.")
    scenario(
        "Cost containment", ScenarioStatus.REJECTED, executive,
        "A smaller raise in January, a company-wide hiring freeze for half a year and a smaller Marketing team.",
        [dict(kind="freeze", department_id=None, start_month=month[1], end_month=month[6]),
         dict(kind="reduce", department_id=department["MKT"], people=3, mode="layoff", start_month=month[2])],
        60, salary=12, submitted_days_ago=55, decided_days_ago=50,
        note="Rejected: Sales and Backend capacity is our bottleneck. The freeze puts more revenue at risk than it "
             "saves, and a 12 % raise is below inflation.")
    db.commit()
    return {"scenarios": 4}
