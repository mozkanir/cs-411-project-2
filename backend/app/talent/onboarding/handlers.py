"""Reactions of the onboarding sub-module to Core HR events (Publish-Subscribe, AD-4, AD-10).

The handlers run inside the publisher's transaction: a hire made by HR or through the
recruitment pipeline is saved together with its onboarding checklist (NFR-REL-03).
"""

from app.platform.events import EventBus
from app.talent.onboarding import service
from app.talent.onboarding.models import ChecklistKind


def on_employee_hired(db, actor, employee_id, **_):
    service.create_for_employee(db, actor, employee_id, ChecklistKind.ONBOARDING)


def on_employee_terminated(db, actor, employee_id, **_):
    service.create_for_employee(db, actor, employee_id, ChecklistKind.OFFBOARDING)


def register(bus: EventBus) -> None:
    bus.subscribe("employee.hired", on_employee_hired)
    bus.subscribe("employee.terminated", on_employee_terminated)
