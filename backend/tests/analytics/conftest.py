"""Fixtures for Module 3 tests: a company founded two years ago with HR, an executive, a payroll
specialist, an engineering lead with six developers (Engineering → Backend) and a three-person
sales team, which is smaller than the minimum group size of 5 (NFR-PRV-08)."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import pytest

from app.analytics.dashboard import kpis
from app.core_hr.attendance.models import AttendanceRecord
from app.core_hr.leave.models import LeaveRequest, LeaveStatus, LeaveType

PASSWORD = "password123"


@dataclass
class Person:
    email: str
    employee_id: int | None = None
    password: str = PASSWORD


@dataclass
class Org:
    hr: Person
    executive: Person
    payroll: Person
    lead: Person
    devs: list[Person]
    sales: list[Person]
    engineering: int
    backend: int
    sales_department: int
    dev_position: int
    sales_position: int
    hired: date
    everyone: list[Person] = field(default_factory=list)


def last_month():
    return kpis.last_months(date.today(), 1)[0]


def workdays(month) -> list[date]:
    first, last = kpis.bounds(month)
    return [first + timedelta(days=i) for i in range((last - first).days + 1)
            if (first + timedelta(days=i)).weekday() < 5]


@pytest.fixture
def org(client, make_user, login) -> Org:
    make_user("hr@hrm.local", "hr")
    make_user("ceo@hrm.local", "executive")
    make_user("pay@hrm.local", "payroll")
    make_user("lena@company.com", "employee", "manager")  # reused when Lena is hired
    login("hr@hrm.local")

    def department(name, code, parent=None):
        return client.post("/api/departments", json={"name": name, "code": code, "parent_id": parent}).json()["id"]

    def position(title, department_id, seats):
        return client.post("/api/positions", json={"title": title, "department_id": department_id,
                                                   "planned_headcount": seats}).json()["id"]

    eng = department("Engineering", "ENG")
    backend = department("Backend", "BE", eng)
    sales = department("Sales", "SAL")
    lead_position, dev_position, sales_position = (position("Engineering Lead", eng, 2), position("Developer", backend, 10),
                                                   position("Sales Representative", sales, 4))
    hired = date.today() - timedelta(days=730)

    def hire(first, position_id, manager_id=None):
        email = f"{first.lower()}@company.com"
        created = client.post("/api/employees", json={
            "first_name": first, "last_name": "Test", "email": email, "position_id": position_id,
            "manager_id": manager_id, "hire_date": str(hired)}).json()
        return Person(email, created["employee"]["id"], created["temporary_password"] or PASSWORD)

    lena = hire("Lena", lead_position)
    devs = [hire(name, dev_position, lena.employee_id) for name in ["Ada", "Bora", "Cem", "Deniz", "Ece", "Fikret"]]
    team = [hire(name, sales_position) for name in ["Selin", "Sinan", "Sude"]]
    return Org(hr=Person("hr@hrm.local"), executive=Person("ceo@hrm.local"), payroll=Person("pay@hrm.local"),
               lead=lena, devs=devs, sales=team, engineering=eng, backend=backend, sales_department=sales,
               dev_position=dev_position, sales_position=sales_position, hired=hired, everyone=[lena, *devs, *team])


@pytest.fixture
def as_person(login):
    def _as(person: Person):
        login(person.email, person.password)
    return _as


@pytest.fixture
def dashboard(client):
    def _get(**params):
        response = client.get("/api/analytics/dashboard", params=params)
        assert response.status_code == 200, response.text
        return response.json()
    return _get


@pytest.fixture
def attend(db):
    """Check-ins for every working day of a month: 8 hours, or ``hours[(employee_id, day)]``."""

    def _attend(people, month, skip=(), hours=None):
        rows = []
        for person in people:
            for day in workdays(month):
                if (person.employee_id, day) in skip:
                    continue
                start = datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc)
                worked = (hours or {}).get((person.employee_id, day), 8)
                rows.append(AttendanceRecord(employee_id=person.employee_id, work_date=day, check_in=start,
                                             check_out=start + timedelta(hours=worked)))
        db.add_all(rows)
        db.commit()
    return _attend


@pytest.fixture
def leave(db):
    """An approved leave request written directly, like an old, already decided request."""

    def _leave(person, code, first: date, last: date, days: int):
        leave_type = db.query(LeaveType).filter_by(code=code).one()
        db.add(LeaveRequest(employee_id=person.employee_id, leave_type_id=leave_type.id, start_date=first,
                            end_date=last, days=days, status=LeaveStatus.APPROVED, decided_by_name="Test"))
        db.commit()
    return _leave
