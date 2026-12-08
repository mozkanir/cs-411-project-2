"""The name Module 4 shows for a person."""

from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees


def person_name(db: Session, user) -> str:
    """The full name in the employee record; the account name for people without a record (e.g. the administrator).

    The two can differ: an account that existed before its owner was hired keeps the name it was created with.
    """
    employee = employees.viewer_record(db, user)
    return employee.full_name if employee else user.full_name
