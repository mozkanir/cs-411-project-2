"""Fixtures for Core HR tests: a small company with HR, a manager and a developer."""

from dataclasses import dataclass
from datetime import date, timedelta

import pytest

HR_EMAIL = "hr@hrm.local"


@dataclass
class Person:
    id: int
    email: str
    password: str


@dataclass
class Team:
    hr: Person
    lead: Person
    dev: Person
    other: Person  # works in the company but does not report to the lead


@pytest.fixture
def team(client, make_user, login) -> Team:
    make_user(HR_EMAIL, "hr")
    login(HR_EMAIL)
    dept = client.post("/api/departments", json={"name": "Engineering", "code": "ENG"}).json()

    def position(title):
        return client.post("/api/positions", json={"title": title, "department_id": dept["id"],
                                                   "planned_headcount": 5}).json()["id"]

    lead_pos, dev_pos = position("Lead"), position("Developer")
    hired = date.today() - timedelta(days=400)

    def hire(first, position_id, manager_id=None):
        email = f"{first.lower()}@company.com"
        body = {"first_name": first, "last_name": "Test", "email": email, "position_id": position_id,
                "manager_id": manager_id, "hire_date": str(hired)}
        created = client.post("/api/employees", json=body).json()
        return Person(created["employee"]["id"], email, created["temporary_password"])

    # HR also gets an employee record, so that HR can request leave too.
    hr_record = client.post("/api/employees", json={
        "first_name": "Hana", "last_name": "Test", "email": HR_EMAIL, "position_id": lead_pos,
        "hire_date": str(hired)}).json()
    lead = hire("Lena", lead_pos)
    dev = hire("Deniz", dev_pos, manager_id=lead.id)
    other = hire("Omer", dev_pos)
    return Team(hr=Person(hr_record["employee"]["id"], HR_EMAIL, "password123"), lead=lead, dev=dev, other=other)

