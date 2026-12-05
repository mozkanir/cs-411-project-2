"""System roles. They map to the stakeholders in docs/stakeholders.md."""

from enum import StrEnum


class Role(StrEnum):
    EMPLOYEE = "employee"
    MANAGER = "manager"
    HR = "hr"
    RECRUITER = "recruiter"
    PAYROLL = "payroll"
    EXECUTIVE = "executive"
    CANDIDATE = "candidate"
    ADMIN = "admin"


# Everyone who works inside the company; candidates are external users.
INTERNAL_ROLES = tuple(role for role in Role if role is not Role.CANDIDATE)
