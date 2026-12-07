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
"""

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
from app.config import Settings
from app.core_hr.employees.models import Contract, Employee, EmploymentStatus, JobHistory
from app.core_hr.organization.models import Department, Position
from app.errors import ValidationFailed
from app.platform.users.models import User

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
