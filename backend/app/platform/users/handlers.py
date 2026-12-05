"""Reactions of the user-account module to business events (AD-4)."""

from app.platform.events import EventBus
from app.platform.users import service


def on_employee_terminated(db, actor, user_id, **_):
    # A former employee can no longer sign in.
    service.deactivate_account(db, actor, user_id, "employment ended")


def register(bus: EventBus) -> None:
    bus.subscribe("employee.terminated", on_employee_terminated)
