"""Demo data: a company with departments, employees, contracts, a year of attendance, leave and
turnover, salary components, HR requests, approved payroll runs, talent data, for Module 3 business
figures, workforce plans, attrition model runs and skill targets, and for Module 4 policies, workflows,
recommendations, surveys and recognition programs.

Run on an empty database (the configured one, or another with --database):

    uv run python -m app.seed                      # 300 employees
    uv run python -m app.seed --employees 1000
    uv run python -m app.seed --database sqlite:///./demo.db

The script refuses to touch a database that already has employees. Every seeded
account, including the demo accounts below, uses the password ``demo12345``.

The performance tests call ``populate`` to build 5,000 employees (NFR-PERF-01/02, NFR-PERF-04).
"""

import argparse
import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.config import Settings, load_settings
from app.core_hr.attendance.models import Arrangement, AttendanceRecord, WorkArrangement
from app.core_hr.calendar import month_range
from app.core_hr.employees.models import Contract, Employee, EmploymentStatus, JobHistory
from app.core_hr.leave import service as leave_service
from app.core_hr.leave.models import LeaveRequest, LeaveStatus, LeaveType
from app.core_hr.organization.models import Department, Position
from app.core_hr.payroll import service as payroll_service
from app.core_hr.payroll.models import ComponentKind, SalaryComponent
from app.core_hr.requests.models import HRRequest, RequestCategory, RequestStatus
from app import seed_ai, seed_analytics, seed_talent
from app.database import Database, create_db_engine
from app.platform.events import bus
from app.platform.notifications import handlers as notification_handlers
from app.platform.notifications.models import Notification
from app.platform.privacy import configure_encryption, derive_key
from app.platform.security import hash_password
from app.platform.users import handlers as user_handlers
from app.platform.users import service as users_service
from app.platform.users.models import User

DEMO_PASSWORD = "demo12345"

FIRST_NAMES = [
    "Ahmet", "Mehmet", "Mustafa", "Ali", "Hüseyin", "Hasan", "İbrahim", "Emre", "Burak", "Can", "Deniz", "Efe",
    "Kerem", "Mert", "Ozan", "Serkan", "Tolga", "Umut", "Volkan", "Yusuf", "Ayşe", "Fatma", "Zeynep", "Elif",
    "Merve", "Esra", "Selin", "Defne", "Ebru", "Gizem", "İrem", "Melis", "Nazlı", "Özge", "Pınar", "Seda",
    "Tuğba", "Yasemin", "Ece", "Buse",
]
LAST_NAMES = [
    "Yılmaz", "Kaya", "Demir", "Şahin", "Çelik", "Yıldız", "Yıldırım", "Öztürk", "Aydın", "Özdemir", "Arslan",
    "Doğan", "Kılıç", "Aslan", "Çetin", "Kara", "Koç", "Kurt", "Özkan", "Şimşek", "Polat", "Erdoğan", "Güneş",
    "Aksoy", "Tekin", "Bulut", "Korkmaz", "Uçar", "Tan", "Ergin",
]
ASCII = str.maketrans("çğıİöşüÇĞÖŞÜ", "cgiIosuCGOSU")

# (name, code, parent code, share of the workforce, job titles from senior to junior)
DEPARTMENTS = [
    ("Executive Office", "EXEC", None, 0.01, ["Chief Operating Officer"]),
    ("People & Culture", "HR", None, 0.05, ["HR Business Partner", "HR Specialist", "Payroll Specialist", "Recruiter"]),
    ("Engineering", "ENG", None, 0.06, ["Engineering Manager", "Software Architect"]),
    ("Backend", "BE", "ENG", 0.15, ["Senior Backend Developer", "Backend Developer", "Junior Backend Developer"]),
    ("Frontend", "FE", "ENG", 0.10, ["Senior Frontend Developer", "Frontend Developer", "Junior Frontend Developer"]),
    ("Quality Assurance", "QA", "ENG", 0.06, ["QA Lead", "QA Engineer"]),
    ("Sales", "SAL", None, 0.20, ["Sales Manager", "Account Executive", "Sales Representative"]),
    ("Marketing", "MKT", None, 0.08, ["Marketing Manager", "Content Specialist", "Marketing Specialist"]),
    ("Finance", "FIN", None, 0.07, ["Finance Manager", "Accountant", "Financial Analyst"]),
    ("Operations", "OPS", None, 0.22, ["Operations Manager", "Operations Specialist", "Support Specialist"]),
]
# Monthly gross salary range for the head of a department, then for each title level.
SALARY = [(150_000, 190_000), (80_000, 110_000), (55_000, 80_000), (38_000, 55_000), (30_000, 38_000)]

# Chance that an employee of the department left in the last two years, and why people leave.
EXIT_CHANCE = {"SAL": 0.34, "OPS": 0.22, "MKT": 0.14, "FE": 0.12, "BE": 0.1, "HR": 0.08, "QA": 0.08, "FIN": 0.07,
               "ENG": 0.04}
EXIT_REASONS = ["Resignation", "Better offer elsewhere", "End of contract", "Relocation", "Career change", "Dismissal"]
EXIT_WEIGHTS = [40, 22, 14, 10, 9, 5]

# Sick leave is more common in some departments.
SICK_FACTOR = {"OPS": 1.6, "SAL": 1.3, "HR": 1.1}

# Module 3 (3.2.3): every person has a hidden propensity to leave between 0 and 1. It makes exits more
# likely and leaves the traces the attrition model can learn from: more overtime (rising before an exit),
# more sick and unexcused days, pay at the low end of the range, fewer raises and, sometimes, a lower
# rating. The propensity itself is never stored.
def _exit_factor(propensity: float) -> float:
    return 2.5 * propensity ** 1.5  # 1.0 on average, so the department exit rates stay the same

DEMO_ACCOUNTS = {
    "hr": ("hr@hrm.demo", ["employee", "hr", "manager"]),
    "manager": ("manager@hrm.demo", ["employee", "manager"]),
    "payroll": ("payroll@hrm.demo", ["employee", "payroll"]),
    "employee": ("employee@hrm.demo", ["employee"]),
    "executive": ("executive@hrm.demo", ["employee", "executive", "manager"]),
    "recruiter": ("recruiter@hrm.demo", ["employee", "recruiter"]),
}


@dataclass
class SeedResult:
    employees: int = 0
    active: int = 0
    departments: int = 0
    attendance_days: int = 0
    leave_requests: int = 0
    payroll_run: str | None = None
    payroll_runs: int = 0
    accounts: dict[str, str] = field(default_factory=dict)
    talent: dict = field(default_factory=dict)
    analytics: dict = field(default_factory=dict)
    ai: dict = field(default_factory=dict)


def _months_back(today: date, months: int) -> tuple[int, int]:
    index = today.year * 12 + today.month - 1 - months
    return index // 12, index % 12 + 1


def _workdays(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def populate(db: Session, employees: int = 300, attendance: bool = True, payroll: bool = True,
             settings: Settings | None = None, seed: int = 411, password_hash: str | None = None,
             history_months: int = 12) -> SeedResult:
    """Fill an empty database. Leave and, with ``attendance``, check-ins cover the last ``history_months``
    complete months; ``payroll`` approves the runs of those months except the last one, which is left for
    the demo (needs ``settings``)."""
    rng = random.Random(seed)
    today = date.today()
    result = SeedResult()
    password_hash = password_hash or hash_password(DEMO_PASSWORD, rounds=10)
    utc = timezone.utc

    # ----- Organization -----
    departments: dict[str, Department] = {}
    for name, code, parent, _share, _titles in DEPARTMENTS:
        departments[code] = Department(name=name, code=code, parent_id=departments[parent].id if parent else None,
                                       description=f"The {name.lower()} team.")
        db.add(departments[code])
        db.flush()
    result.departments = len(departments)

    # How many people each department gets; the CEO is extra.
    counts = {code: max(2, round(share * (employees - 1))) for _n, code, _p, share, _t in DEPARTMENTS}
    counts["OPS"] += (employees - 1) - sum(counts.values())

    positions: dict[tuple[str, int], Position] = {}
    ceo_position = Position(title="Chief Executive Officer", department_id=departments["EXEC"].id, grade="C",
                            planned_headcount=1)
    db.add(ceo_position)
    for name, code, _parent, _share, titles in DEPARTMENTS:
        if code != "EXEC":
            positions[(code, 0)] = Position(title=f"Head of {name}", department_id=departments[code].id,
                                            grade="L5", planned_headcount=1)
        for level, title in enumerate(titles, start=1):
            positions[(code, level)] = Position(title=title, department_id=departments[code].id,
                                                grade=f"L{max(1, 5 - level)}", planned_headcount=0)
    db.add_all(positions.values())
    db.flush()

    # ----- People -----
    used_emails: set[str] = set()

    def person(first, last, email, years) -> Employee:
        first = first or rng.choice(FIRST_NAMES)
        last = last or rng.choice(LAST_NAMES)
        if email is None:
            base = f"{first}.{last}".lower().translate(ASCII)
            email, n = f"{base}@company.com", 1
            while email in used_emails:
                n += 1
                email = f"{base}{n}@company.com"
        used_emails.add(email)
        hire = today - timedelta(days=rng.randint(40, years * 365))
        return Employee(
            first_name=first, last_name=last, email=email, hire_date=hire,
            phone=f"+90 5{rng.randint(30, 59)} {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}",
            address=f"{rng.choice(['Çankaya, Ankara', 'Kadıköy, İstanbul', 'Karşıyaka, İzmir', 'Nilüfer, Bursa'])}",
            birth_date=hire - timedelta(days=rng.randint(22 * 365, 45 * 365)),
            national_id=str(rng.randint(10**10, 10**11 - 1)),
            iban="TR" + "".join(str(rng.randint(0, 9)) for _ in range(24)),
        )

    people: list[tuple[Employee, User, Position, int]] = []  # employee, user, position, level

    def add(employee: Employee, user: User, position: Position, level: int, manager: Employee | None):
        employee.department_id, employee.position_id = position.department_id, position.id
        employee.manager_id = manager.id if manager else None
        db.add(user)
        db.flush()
        employee.user_id = user.id
        people.append((employee, user, position, level))
        return employee

    def new(roles=("employee",), email=None, first=None, last=None, years=6):
        e = person(first, last, email, years)
        u = User(email=e.email, full_name=f"{e.first_name} {e.last_name}", password_hash=password_hash, is_active=True)
        u.set_roles(list(roles))
        return e, u

    # The CEO and the department heads first, so that everyone else can report to them.
    e, u = new(DEMO_ACCOUNTS["executive"][1], DEMO_ACCOUNTS["executive"][0], "Selin", "Aksoy", years=8)
    ceo = add(e, u, ceo_position, 0, None)
    db.add(ceo)
    db.flush()
    heads: dict[str, Employee] = {}
    for _name, code, parent, _share, _titles in DEPARTMENTS:
        if code == "EXEC":
            heads[code] = ceo
            continue
        if code == "HR":
            e, u = new(DEMO_ACCOUNTS["hr"][1], DEMO_ACCOUNTS["hr"][0], "Elif", "Yıldız", years=7)
        elif code == "BE":
            e, u = new(DEMO_ACCOUNTS["manager"][1], DEMO_ACCOUNTS["manager"][0], "Kerem", "Demir", years=5)
        else:
            e, u = new(("employee", "manager"))
        boss = heads[parent] if parent else ceo
        heads[code] = add(e, u, positions[(code, 0)], 0, boss)
        db.add(heads[code])
        db.flush()

    special = {("HR", 3): "payroll", ("HR", 4): "recruiter", ("BE", 2): "employee"}
    for _name, code, _parent, _share, titles in DEPARTMENTS:
        remaining = counts[code] - (0 if code == "EXEC" else 1)
        for i in range(remaining):
            level = 1 + min(len(titles) - 1, int(rng.random() ** 0.8 * len(titles)))
            if i < len(titles):
                level = i + 1  # every title is filled at least once
            demo = special.get((code, level))
            if demo and DEMO_ACCOUNTS[demo][0] not in used_emails:
                names = {"payroll": ("Can", "Tekin"), "recruiter": ("Melis", "Ergin"), "employee": ("Deniz", "Kaya")}[demo]
                e, u = new(DEMO_ACCOUNTS[demo][1], DEMO_ACCOUNTS[demo][0], *names, years=4)
            else:
                e, u = new()
            add(e, u, positions[(code, level)], level, heads[code])
    db.add_all(p[0] for p in people)
    db.flush()
    for employee, *_ in people:
        employee.employee_no = f"E{employee.id:05d}"

    # Some people have left (not department heads or demo accounts). Most exits fall in the last two
    # years, with more turnover in Sales and Operations, so the analytics dashboard has a story to tell.
    demo_emails = {email for email, _ in DEMO_ACCOUNTS.values()}
    code_of = {d.id: code for code, d in departments.items()}
    risk_rng = random.Random(seed * 7 + 3)  # separate stream: the propensity does not shift the other draws
    propensity = {e.id: (0.3 if level == 0 or u.email in demo_emails else risk_rng.random())
                  for e, u, _p, level in people}
    # The retention story of the demo: a senior backend developer, a top performer and successor of the
    # Head of Backend, who works a lot of overtime, earns less than peers and has had no raise for years.
    star = next((e for e, u, pos, level in people if code_of[e.department_id] == "BE" and level == 1
                 and u.email not in demo_emails), None)
    if star is not None:
        propensity[star.id] = 0.97
        star.hire_date = today - timedelta(days=1320)
    for employee, user, _position, level in people:
        if level == 0 or user.email in demo_emails or employee is star:
            continue
        code = code_of[employee.department_id]
        if rng.random() < EXIT_CHANCE.get(code, 0.1) * _exit_factor(propensity[employee.id]):  # left within the last two years
            recent = code == "SAL" and rng.random() < 0.5  # Sales lost more people lately
            first, last = max(employee.hire_date + timedelta(days=30), today - timedelta(days=730)), today - timedelta(days=5)
            if recent:
                first = max(first, today - timedelta(days=200))
        elif rng.random() < 0.05:  # left earlier
            first, last = employee.hire_date + timedelta(days=30), today - timedelta(days=731)
        else:
            continue
        if first >= last:
            continue
        employee.status = EmploymentStatus.TERMINATED
        employee.termination_date = first + timedelta(days=rng.randint(0, (last - first).days))
        employee.termination_reason = rng.choices(EXIT_REASONS, weights=EXIT_WEIGHTS)[0]
        user.is_active = False

    # Planned headcount: the filled seats plus a few open ones.
    filled: dict[int, int] = {}
    for employee, *_ in people:
        if employee.status == EmploymentStatus.ACTIVE:
            filled[employee.position_id] = filled.get(employee.position_id, 0) + 1
    for position in [ceo_position, *positions.values()]:
        position.planned_headcount = max(1, filled.get(position.id, 0) + (rng.randint(0, 2) if position.grade != "L5" else 0))

    # ----- Contracts and job history -----
    rows_contract, rows_history = [], []
    for employee, _user, position, level in people:
        low, high = SALARY[min(level, len(SALARY) - 1)]
        p = propensity[employee.id]
        quantile = min(1.0, max(0.0, 0.5 * rng.random() + 0.5 * (1 - p)))  # people who leave are often paid less
        salary = Decimal(int(low + quantile * (high - low)) // 500 * 500)
        end = employee.termination_date
        if (today - employee.hire_date).days > 500 and rng.random() < 0.6 * (1.15 - p) and employee is not star:  # one raise
            raise_on = employee.hire_date + timedelta(days=rng.randint(200, (today - employee.hire_date).days - 100))
            if not end or raise_on < end:
                rows_contract.append(Contract(employee_id=employee.id, contract_type="permanent",
                                              start_date=employee.hire_date, end_date=raise_on - timedelta(days=1),
                                              salary=str(money(salary * Decimal("0.88")))))
                rows_contract.append(Contract(employee_id=employee.id, contract_type="permanent", start_date=raise_on,
                                              end_date=end, salary=str(money(salary))))
                rows_history.append(JobHistory(employee_id=employee.id, department_id=position.department_id,
                                               position_id=position.id, manager_id=employee.manager_id,
                                               start_date=employee.hire_date, end_date=end, reason="Hired"))
                continue
        rows_contract.append(Contract(employee_id=employee.id, contract_type="permanent",
                                      start_date=employee.hire_date, end_date=end, salary=str(money(salary))))
        rows_history.append(JobHistory(employee_id=employee.id, department_id=position.department_id,
                                       position_id=position.id, manager_id=employee.manager_id,
                                       start_date=employee.hire_date, end_date=end, reason="Hired"))
    db.add_all(rows_contract + rows_history)

    active = [p for p in people if p[0].status == EmploymentStatus.ACTIVE]
    result.employees, result.active = len(people), len(active)

    # ----- Work arrangements -----
    for employee, *_ in active:
        roll = rng.random()
        if roll > 0.6:
            arrangement = Arrangement.HYBRID if roll < 0.85 else Arrangement.REMOTE if roll < 0.95 else Arrangement.FLEXIBLE
            db.add(WorkArrangement(employee_id=employee.id, arrangement=arrangement))

    # ----- Leave and attendance for the last ``history_months`` months (bulk insert) -----
    # Annual leave (more in summer), sick leave (more in winter and in Operations and Sales), a few
    # unexcused absences, and overtime that peaks in release months (Engineering) and at quarter ends
    # (Sales). The analytics dashboard (Module 3) reads all of it.
    leave_service.ensure_default_leave_types(db, settings or Settings())
    types = {t.code: t for t in db.scalars(select(LeaveType)).all()}
    history = [_months_back(today, back) for back in range(history_months, 0, -1)]
    used: dict[tuple[int, str, int], int] = {}  # (employee, leave code, year) -> days, kept under the entitlement
    leave_rows, attendance_rows = [], []
    for year, month in history:
        first, last = month_range(year, month)
        workdays = _workdays(first, last)
        crunch_eng = (today.year * 12 + today.month - (year * 12 + month)) in (1, 4, 8)  # release months
        quarter_end = month in (3, 6, 9, 12)
        for employee, _user, _position, _level in people:
            days = [d for d in workdays if d >= employee.hire_date
                    and (employee.termination_date is None or d <= employee.termination_date)]
            if not days:
                continue
            code = code_of[employee.department_id]
            off: set[date] = set()

            def take(kind: str, length: int, reason: str) -> None:
                free = [d for d in days if d not in off]
                limit = {"ANNUAL": 9, "SICK": 10}.get(kind)
                key = (employee.id, kind, year)
                if limit is not None:
                    length = min(length, limit - used.get(key, 0))
                if length <= 0 or len(free) < length:
                    return
                start_at = rng.randrange(len(free) - length + 1)
                block = free[start_at:start_at + length]
                if any((b - a).days > 3 for a, b in zip(block, block[1:])):
                    return  # not one continuous stretch (another leave sits in between)
                off.update(block)
                used[key] = used.get(key, 0) + length
                leave_rows.append(LeaveRequest(employee_id=employee.id, leave_type_id=types[kind].id,
                                               start_date=block[0], end_date=block[-1], days=length,
                                               status=LeaveStatus.APPROVED, decided_by_name="Seed", reason=reason))

            holiday = 0.3 if month in (7, 8) else 0.18 if month == 12 else 0.1
            if rng.random() < holiday:
                kind = "UNPAID" if rng.random() < 0.1 else "ANNUAL"
                take(kind, rng.randint(2, 5), "Holiday" if kind == "ANNUAL" else "Personal matters")
            sick = ((0.17 if month in (12, 1, 2) else 0.11 if month in (3, 11) else 0.06) * SICK_FACTOR.get(code, 1)
                    * (0.4 + 1.3 * propensity[employee.id]))
            if rng.random() < sick:
                take("SICK", rng.choices([1, 2, 3, 4, 5], weights=[30, 30, 20, 12, 8])[0], "Flu")
            if not attendance:
                continue
            overtime_chance = 0.15
            if crunch_eng and code in ("BE", "FE", "QA"):
                overtime_chance = 0.42
            elif quarter_end and code == "SAL":
                overtime_chance = 0.35
            p = propensity[employee.id]
            overtime_chance *= 0.4 + 1.3 * p
            before_exit = employee.termination_date and 0 <= (employee.termination_date - first).days < 100
            if before_exit:
                overtime_chance *= 1.5  # the months before a resignation
            extra = 1 if p > 0.75 else 0
            no_show = (0.015 if code in ("OPS", "SAL") else 0.007) * (0.3 + 1.6 * p) * (2 if before_exit else 1)
            for day in days:
                if day in off or rng.random() < no_show:
                    continue
                start = datetime(day.year, day.month, day.day, 5, 30, tzinfo=utc) + timedelta(minutes=rng.randint(0, 60))
                hours = 8 + rng.uniform(-0.25, 0.25)
                if rng.random() < overtime_chance:
                    hours += rng.choice([0.5, 1, 1.5, 2, 3]) + extra
                attendance_rows.append({"employee_id": employee.id, "work_date": day, "check_in": start,
                                        "check_out": start + timedelta(hours=hours)})
    # Leave waiting for the manager's decision.
    for employee, *_ in active:
        if rng.random() < 0.06:
            start = today + timedelta(days=rng.randint(10, 40))
            start += timedelta(days=(7 - start.weekday()) % 7)
            leave_rows.append(LeaveRequest(employee_id=employee.id, leave_type_id=types["ANNUAL"].id, start_date=start,
                                           end_date=start + timedelta(days=4), days=5, status=LeaveStatus.PENDING,
                                           reason="Holiday"))
    db.add_all(leave_rows)
    result.leave_requests = len(leave_rows)
    for i in range(0, len(attendance_rows), 5000):
        db.execute(insert(AttendanceRecord), attendance_rows[i:i + 5000])
    result.attendance_days = len(attendance_rows)
    last_year, last_month = _months_back(today, 1)

    # ----- Salary components -----
    for employee, *_ in people:
        if rng.random() < 0.5:
            db.add(SalaryComponent(employee_id=employee.id, kind=ComponentKind.BENEFIT, name="Meal card",
                                   amount=Decimal("3000.00"), recurring=True))
        if rng.random() < 0.05:
            db.add(SalaryComponent(employee_id=employee.id, kind=ComponentKind.DEDUCTION, name="Private pension",
                                   amount=Decimal("1500.00"), recurring=True))
    for employee, *_ in active:
        if rng.random() < 0.1:
            db.add(SalaryComponent(employee_id=employee.id, kind=ComponentKind.BONUS, name="Performance bonus",
                                   amount=Decimal(rng.randrange(5000, 20000, 500)), recurring=False,
                                   year=last_year, month=last_month))
    # One-time bonuses in earlier months: Sales commission at quarter ends and a year-end bonus.
    for year, month in history[:-1]:
        first, last = month_range(year, month)
        for employee, *_ in people:
            if employee.hire_date > last or (employee.termination_date and employee.termination_date < first):
                continue
            if month in (3, 6, 9, 12) and code_of[employee.department_id] == "SAL" and rng.random() < 0.6:
                db.add(SalaryComponent(employee_id=employee.id, kind=ComponentKind.BONUS, name="Sales commission",
                                       amount=Decimal(rng.randrange(4000, 16000, 500)), recurring=False,
                                       year=year, month=month))
            if month == 12 and rng.random() < 0.35:
                db.add(SalaryComponent(employee_id=employee.id, kind=ComponentKind.BONUS, name="Year-end bonus",
                                       amount=Decimal(rng.randrange(8000, 30000, 1000)), recurring=False,
                                       year=year, month=month))

    # ----- HR requests -----
    subjects = [
        (RequestCategory.EMPLOYMENT_CERTIFICATE, "Employment certificate for a visa application"),
        (RequestCategory.SALARY_CERTIFICATE, "Salary certificate for a bank loan"),
        (RequestCategory.DOCUMENT_UPDATE, "Please add my new certificate"),
    ]
    for employee, *_ in rng.sample(active, min(8, len(active))):
        category, subject = rng.choice(subjects)
        db.add(HRRequest(employee_id=employee.id, category=category, subject=subject, status=RequestStatus.OPEN))
    db.commit()

    # ----- Module 2: competencies and recruitment (app/seed_talent.py) -----
    result.talent = seed_talent.populate(db, rng, settings, password_hash,
                                         {role: email for role, (email, _) in DEMO_ACCOUNTS.items()},
                                         propensity=propensity, stars={star.id} if star else set())

    # ----- Approved payroll runs up to the month before last; last month is left for the demo -----
    if payroll and settings is not None:
        actor = db.scalar(select(User).where(User.email == DEMO_ACCOUNTS["payroll"][0]))
        for back in range(max(history_months, 2), 1, -1):
            year, month = _months_back(today, back)
            run = payroll_service.create_run(db, settings, actor, year, month)
            payroll_service.approve(db, actor, run.id)
            result.payroll_runs += 1
            result.payroll_run = payroll_service.period_name(year, month)
        # People read their older payslip notifications long ago; only the newest one is unread.
        db.execute(update(Notification).where(Notification.title == "Your payslip is ready",
                                              ~Notification.body.contains(result.payroll_run)).values(is_read=True))
        db.commit()

    # ----- Module 3: business figures for the productivity indicators (app/seed_analytics.py) -----
    result.analytics = seed_analytics.populate(db, rng, today, password_hash=password_hash)
    result.employees += result.analytics["signed_hires"]  # people who have signed and start next month
    if settings is not None and history_months >= 6:  # the attrition model needs a year of attendance
        result.analytics.update(seed_analytics.retention(db, settings, today, star.id if star else None))
    result.analytics.update(seed_analytics.skills(db, today, seed))  # skill targets and suggestions (3.2.4)
    result.analytics.update(seed_analytics.scenarios(db, today))  # workforce scenarios (3.2.5)

    # ----- Module 4: policies, workflows, recommendations, surveys, recognition (app/seed_ai.py) -----
    if settings is not None:
        result.ai = seed_ai.populate(db, settings, today, seed)

    result.accounts = {role: email for role, (email, _) in DEMO_ACCOUNTS.items()}
    return result


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fill an empty HRM database with demo data.")
    parser.add_argument("--employees", type=int, default=300, help="number of employees (default 300)")
    parser.add_argument("--database", help="database URL, e.g. sqlite:///./demo.db (default: config.yaml)")
    args = parser.parse_args(argv)
    if args.employees < 20:
        parser.error("use at least 20 employees")

    settings = load_settings()
    if args.database:
        settings.app.database_url = args.database
    configure_encryption(settings.security.encryption_key or derive_key(settings.security.secret_key))
    database = Database(create_db_engine(settings.app.database_url))
    database.create_tables()
    bus.clear()
    notification_handlers.register(bus)
    user_handlers.register(bus)

    with database.session_factory() as db:
        if db.scalar(select(func.count()).select_from(Employee)):
            print(f"{settings.app.database_url} already has employees. Use an empty database, e.g. "
                  "--database sqlite:///./demo.db", file=sys.stderr)
            return 1
        users_service.ensure_bootstrap_admin(db, settings)
        result = populate(db, args.employees, settings=settings)

    print(f"Seeded {settings.app.database_url}")
    print(f"  {result.employees} employees ({result.active} active) in {result.departments} departments")
    print(f"  {result.attendance_days} attendance days, {result.leave_requests} leave requests")
    print(f"  {result.payroll_runs} approved payroll runs, the latest for {result.payroll_run}")
    print(f"  {result.talent['competencies']} competencies, {result.talent['assessed_levels']} assessed levels, "
          f"{result.talent['applications']} job applications")
    print(f"  {result.talent['reviews']} completed reviews last cycle, {result.talent['checklists']} onboarding/offboarding checklists")
    print(f"  {result.talent['trainings']} trainings ({result.talent['enrollments']} enrollments), "
          f"{result.talent['career_paths']} career paths, {result.talent['potential_ratings']} potential ratings")
    print(f"  {result.talent['past_hires']} past hires through recruitment, "
          f"{result.analytics['business_figures']} months of business figures")
    print(f"  {result.analytics['workforce_plans']} workforce plans (one approved, one draft), "
          f"{result.analytics['signed_hires']} signed hires and {result.analytics['resignations']} resignation "
          "for next month")
    if result.analytics.get("attrition_runs"):
        print(f"  {result.analytics['attrition_runs']} attrition model runs ({result.analytics['high_risk']} people at "
              f"high risk), {result.analytics['retention_actions']} retention actions")
    if result.analytics.get("skill_targets"):
        print(f"  {result.analytics['skill_targets']} strategic skill targets, {result.analytics['role_suggestions']} role "
              f"suggestion, {result.analytics['unassessed']} new hires not assessed yet")
    if result.analytics.get("scenarios"):
        print(f"  {result.analytics['scenarios']} workforce scenarios (submitted, draft, accepted, rejected)")
    if result.ai:
        print(f"  {result.ai['policies']} policies, {result.ai['workflows']} workflow requests, "
              f"{result.ai['recommendations']} recommendations")
        print(f"  {result.ai['surveys']} surveys with {result.ai['survey_answers']} anonymous responses, "
              f"{result.ai['nominations']} nominations and {result.ai['awards']} awards")
    print(f"Demo accounts (password '{DEMO_PASSWORD}'):")
    for role, email in result.accounts.items():
        print(f"  {role:<10} {email}")
    print(f"  {'admin':<10} {settings.security.bootstrap_admin_email} (bootstrap administrator)")
    print(f"  {'candidate':<10} {result.talent['candidate']} (external job applicant)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
