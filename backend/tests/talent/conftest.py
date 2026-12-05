"""Fixtures for Module 2 tests: a small company with HR, a recruiter, a manager and a developer,
three competencies, and helpers for the recruitment flow."""

import json
from dataclasses import dataclass
from datetime import date, timedelta

import pytest

PASSWORD = "password123"
PDF = b"%PDF-1.4 test cv"


@dataclass
class Person:
    email: str
    password: str = PASSWORD
    user_id: int | None = None
    employee_id: int | None = None


@dataclass
class Company:
    hr: Person
    recruiter: Person
    lead: Person  # manager of dev
    dev: Person
    other: Person  # a colleague of dev who does not manage anyone
    department_id: int
    lead_position: int
    dev_position: int  # Backend Developer: Python 4, SQL 2
    python: int
    sql: int
    communication: int


@pytest.fixture
def company(client, make_user, login) -> Company:
    hr = make_user("hr@hrm.local", "hr")
    recruiter = make_user("rita@hrm.local", "recruiter")
    lead = make_user("lena@company.com", "employee", "manager")  # reused when Lena is hired
    login("hr@hrm.local")

    dept = client.post("/api/departments", json={"name": "Engineering", "code": "ENG"}).json()["id"]

    def position(title, seats):
        return client.post("/api/positions", json={"title": title, "department_id": dept,
                                                   "planned_headcount": seats}).json()["id"]

    lead_pos, dev_pos = position("Engineering Lead", 2), position("Backend Developer", 4)
    hired = str(date.today() - timedelta(days=400))

    def hire(first, position_id, manager_id=None):
        email = f"{first.lower()}@company.com"
        body = {"first_name": first, "last_name": "Test", "email": email, "position_id": position_id,
                "manager_id": manager_id, "hire_date": hired}
        created = client.post("/api/employees", json=body).json()
        return Person(email, created["temporary_password"] or PASSWORD, created["employee"]["user_id"],
                      created["employee"]["id"])

    lena = hire("Lena", lead_pos)
    deniz = hire("Deniz", dev_pos, manager_id=lena.employee_id)
    omer = hire("Omer", dev_pos)

    def competency(name, category):
        return client.post("/api/competencies", json={"name": name, "category": category}).json()["id"]

    python, sql, comm = competency("Python", "Technical"), competency("SQL", "Technical"), \
        competency("Communication", "Soft skills")
    client.put(f"/api/competencies/positions/{dev_pos}",
               json={"items": [{"competency_id": python, "level": 4}, {"competency_id": sql, "level": 2}]})
    return Company(hr=Person("hr@hrm.local", user_id=hr.id), recruiter=Person("rita@hrm.local", user_id=recruiter.id),
                   lead=lena, dev=deniz, other=omer, department_id=dept, lead_position=lead_pos,
                   dev_position=dev_pos, python=python, sql=sql, communication=comm)


@pytest.fixture
def as_person(login):
    def _as(person: Person):
        login(person.email, person.password)
    return _as


@pytest.fixture
def open_posting(client, company, as_person):
    """Requisition by the lead → approved by HR → published by the recruiter. Returns the posting id."""

    def _open(seats=1, visibility="both", position_id=None):
        as_person(company.lead)
        req = client.post("/api/requisitions", json={"position_id": position_id or company.dev_position,
                                                     "seats": seats, "reason": "Team growth"})
        assert req.status_code == 201, req.text
        as_person(company.hr)
        assert client.post(f"/api/requisitions/{req.json()['id']}/approve", json={}).status_code == 200
        as_person(company.recruiter)
        posting = client.post(f"/api/requisitions/{req.json()['id']}/posting",
                              json={"description": "Build and run our HR platform APIs.",
                                    "location": "Ankara", "visibility": visibility})
        assert posting.status_code == 201, posting.text
        return posting.json()["id"]

    return _open


@pytest.fixture
def candidate(client):
    """Register a candidate (this also signs them in) and return their email."""

    def _register(email="cem@mail.com", full_name="Cem Aday"):
        response = client.post("/api/auth/register", json={"email": email, "full_name": full_name,
                                                          "password": PASSWORD})
        assert response.status_code == 201, response.text
        return Person(email, user_id=response.json()["id"])

    return _register


def apply(client, posting_id, skills=(), cv=PDF, content_type="application/pdf", filename="cv.pdf"):
    files = {"cv": (filename, cv, content_type)} if cv is not None else None
    data = {"skills": json.dumps([{"competency_id": c, "level": lvl} for c, lvl in skills]),
            "phone": "+90 555 123 4567", "cover_letter": "I would love to join."}
    return client.post(f"/api/careers/postings/{posting_id}/apply", data=data, files=files)
