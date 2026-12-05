"""Event handlers that turn business events into notifications (Publish-Subscribe, AD-4).

Handlers receive the publisher's database session, so the notification is saved
in the same transaction as the action that caused it.
"""

from app.platform.events import EventBus
from app.platform.notifications import service
from app.platform.users import service as users


def on_user_created(db, user, **_):
    service.notify(
        db,
        user.id,
        "Welcome aboard",
        "Your account is ready. You can change your password from your account page.",
        link="/account.html",
    )


def on_password_reset(db, user, **_):
    service.notify(
        db,
        user.id,
        "Your password was reset",
        "An administrator reset your password. If you did not expect this, contact IT.",
        link="/account.html",
    )


def on_employee_hired(db, full_name, manager_user_id=None, **_):
    if manager_user_id:
        service.notify(db, manager_user_id, "New team member",
                       f"{full_name} joins your team.", link="/employees.html")


def on_employee_terminated(db, full_name, manager_user_id=None, **_):
    if manager_user_id:
        service.notify(db, manager_user_id, "Team member leaving",
                       f"{full_name}'s employment has ended.", link="/employees.html")


def on_manager_assigned(db, full_name, manager_user_id=None, **_):
    if manager_user_id:
        service.notify(db, manager_user_id, "New direct report",
                       f"{full_name} now reports to you.", link="/employees.html")


def on_leave_requested(db, employee_name, leave_type, days, approver_user_id=None, **_):
    if approver_user_id:
        service.notify(db, approver_user_id, "Leave request to review",
                       f"{employee_name} asked for {days} days of {leave_type.lower()}.", link="/leave.html")


def on_leave_decided(approved: bool):
    def handler(db, user_id, leave_type, start_date, end_date, note=None, **_):
        verb = "approved" if approved else "rejected"
        body = f"{leave_type}, {start_date:%d %b} – {end_date:%d %b %Y}."
        if note:
            body += f" Note: {note}"
        service.notify(db, user_id, f"Your leave was {verb}", body, link="/time.html")
    return handler


def on_payroll_approved(db, period, recipients, **_):
    for user_id, payslip_id in recipients:
        service.notify(db, user_id, "Your payslip is ready", f"Your payslip for {period} is available.",
                       link=f"/payslip.html?id={payslip_id}")


def on_hr_request_submitted(db, employee_name, category, submitter_user_id=None, **_):
    for user_id in users.active_ids_with_role(db, "hr"):
        if user_id != submitter_user_id:
            service.notify(db, user_id, "New HR request", f"{employee_name}: {category.lower()}.",
                           link="/requests.html#inbox")


def on_hr_request_resolved(db, user_id, subject, completed, response=None, **_):
    title = "Your HR request is completed" if completed else "Your HR request was rejected"
    body = f"{subject}." + (f" {response}" if response else "")
    service.notify(db, user_id, title, body, link="/requests.html")


def register(bus: EventBus) -> None:
    bus.subscribe("user.created", on_user_created)
    bus.subscribe("user.password_reset", on_password_reset)
    bus.subscribe("employee.hired", on_employee_hired)
    bus.subscribe("employee.terminated", on_employee_terminated)
    bus.subscribe("employee.manager_changed", on_manager_assigned)
    bus.subscribe("leave.requested", on_leave_requested)
    bus.subscribe("leave.approved", on_leave_decided(approved=True))
    bus.subscribe("leave.rejected", on_leave_decided(approved=False))
    bus.subscribe("payroll.approved", on_payroll_approved)
    bus.subscribe("hr_request.submitted", on_hr_request_submitted)
    bus.subscribe("hr_request.resolved", on_hr_request_resolved)
