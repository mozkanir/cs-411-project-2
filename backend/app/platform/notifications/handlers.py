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


# ---------- Module 2: recruitment ----------

def on_requisition_submitted(db, position_title, requested_by_name, actor=None, **_):
    for user_id in users.active_ids_with_role(db, "hr"):
        if actor is None or user_id != actor.id:
            service.notify(db, user_id, "Job requisition to review",
                           f"{requested_by_name} asks to hire for {position_title}.", link="/recruitment.html#requisitions")


def on_requisition_decided(db, approved, position_title, manager_user_id, note=None, **_):
    verb = "approved" if approved else "rejected"
    body = f"{position_title}." + (f" {note}" if note else "")
    service.notify(db, manager_user_id, f"Your job requisition was {verb}", body,
                   link="/recruitment.html#requisitions")


def on_application_submitted(db, posting_title, applicant_name, internal=False, **_):
    kind = "Internal application" if internal else "New application"
    for user_id in users.active_ids_with_role(db, "recruiter"):
        service.notify(db, user_id, kind, f"{applicant_name} applied for {posting_title}.",
                       link="/recruitment.html#pipeline")


def on_application_stage_changed(db, applicant_user_id, posting_title, status_label, **_):
    service.notify(db, applicant_user_id, "Update on your application",
                   f"{posting_title}: {status_label}.", link="/my-applications.html")


def on_interview_scheduled(db, scheduled_at, interviewer_user_ids, applicant_user_id, applicant_name,
                           posting_title, **_):
    when = f"{scheduled_at:%d %b %Y, %H:%M} UTC"
    for user_id in interviewer_user_ids:
        service.notify(db, user_id, "You are an interviewer",
                       f"{applicant_name} for {posting_title}, {when}.", link="/interviews.html")
    service.notify(db, applicant_user_id, "Interview scheduled", f"{posting_title}, {when}.",
                   link="/my-applications.html")


def on_candidate_hired(db, applicant_user_id, posting_title, internal, **_):
    body = (f"Your internal application for {posting_title} was accepted." if internal
            else f"Congratulations! You have been hired as {posting_title}.")
    service.notify(db, applicant_user_id, "Good news about your application", body, link="/my-applications.html")


# ---------- Module 2: onboarding and performance ----------

def on_checklist_created(db, kind, employee_name, start_date, actor=None, **_):
    title = "New onboarding" if kind == "onboarding" else "New offboarding"
    for user_id in users.active_ids_with_role(db, "hr"):
        service.notify(db, user_id, title, f"{employee_name}, starting {start_date:%d %b %Y}.", link="/onboarding.html")


def on_checklist_task_assigned(db, title, assignee_user_id, due_date, employee_name, kind, **_):
    service.notify(db, assignee_user_id, f"New {kind} task", f"{title} ({employee_name}), due {due_date:%d %b}.",
                   link="/onboarding.html#tasks")


def on_review_completed(db, user_id, cycle_name, **_):
    service.notify(db, user_id, "Your performance review is completed",
                   f"{cycle_name}: your manager's assessment is ready.", link="/performance.html")


def on_feedback_requested(db, reviewer_user_id, reviewee_name, **_):
    service.notify(db, reviewer_user_id, "360° feedback requested",
                   f"{reviewee_name} asks for your feedback. Your answer is anonymous.",
                   link="/performance.html#feedback")


def on_feedback_given(db, user_id, from_name, kind, **_):
    title = "You received recognition" if kind == "recognition" else "You received feedback"
    service.notify(db, user_id, title, f"From {from_name}.", link="/performance.html#notes")


# ---------- Module 2: learning ----------

def on_enrollment_requested(db, program_title, employee_name, approver_user_ids, **_):
    for user_id in approver_user_ids:
        service.notify(db, user_id, "Training request to approve", f"{employee_name}: {program_title}.",
                       link="/learning.html#approvals")


def on_enrollment_decided(db, program_title, approved, user_id, **_):
    verb = "approved" if approved else "rejected"
    service.notify(db, user_id, f"Your training request was {verb}", f"{program_title}.", link="/learning.html#mine")


def on_workforce_plan_approved(db, plan_name, approver_name, approver_user_id=None, **_):
    """HR and the other executives learn that the forecast now follows a new plan (Module 3)."""
    recipients = set(users.active_ids_with_role(db, "hr")) | set(users.active_ids_with_role(db, "executive"))
    for user_id in sorted(recipients - {approver_user_id}):
        service.notify(db, user_id, "Workforce plan approved",
                       f"{approver_name} approved \"{plan_name}\". The workforce forecast now follows its objectives.",
                       link="/planning.html")


def on_attrition_model_trained(db, managers, high_risk, trainer_user_id=None, **_):
    """Managers learn that someone in their team now has a high risk (never the person themself);
    HR learns that new risks are available (Module 3, 3.2.3)."""
    for user_id, count in sorted(managers.items()):
        if user_id == trainer_user_id:
            continue
        who = "Someone in your team has" if count == 1 else f"{count} people in your team have"
        service.notify(db, user_id, "Attrition risk in your team",
                       f"{who} a high risk of leaving. Plan a conversation before they decide.",
                       link="/retention.html?tab=people")
    for user_id in sorted(set(users.active_ids_with_role(db, "hr")) - {trainer_user_id}):
        service.notify(db, user_id, "Attrition risks updated",
                       f"The attrition model was retrained: {high_risk} people have a high risk of leaving.",
                       link="/retention.html")


def on_retention_action_planned(db, employee_name, action_label, due_date, planned_by_hr, planner_user_id,
                                manager_user_id=None, **_):
    """HR planned an action: the manager is told. A manager planned one: HR can support it."""
    body = f"{action_label} for {employee_name}, due {due_date:%d %b %Y}."
    if planned_by_hr:
        recipients = {manager_user_id} if manager_user_id else set()
    else:
        recipients = set(users.active_ids_with_role(db, "hr"))
    for user_id in sorted(recipients - {planner_user_id, None}):
        service.notify(db, user_id, "Retention action planned", body, link="/retention.html?tab=actions")


def on_role_suggested(db, employee_user_id, employee_name, position_title, readiness, suggested_by,
                      suggested_by_hr, suggester_user_id, posting_id=None, manager_user_id=None, **_):
    """The employee hears of a role that fits their skills (Module 3, 3.2.4); the manager is told when HR
    suggested it. Deciding to apply stays with the employee."""
    job = " It is open as an internal job: you can apply." if posting_id else ""
    service.notify(db, employee_user_id, "A role that fits your skills",
                   f"{suggested_by} suggests {position_title} for you: you already have {readiness} % of the "
                   f"required skill levels.{job}", link="/jobs.html" if posting_id else "/career.html")
    if suggested_by_hr and manager_user_id and manager_user_id != suggester_user_id:
        service.notify(db, manager_user_id, "Role suggested to your team member",
                       f"{suggested_by} suggested {position_title} to {employee_name} ({readiness} % ready).",
                       link="/skills-intelligence.html?tab=roles")


def on_scenario_submitted(db, scenario_name, submitted_by, submitter_user_id=None, **_):
    """The executives are asked to decide on a workforce scenario (Module 3, 3.2.5)."""
    for user_id in sorted(set(users.active_ids_with_role(db, "executive")) - {submitter_user_id}):
        service.notify(db, user_id, "Scenario waiting for your decision",
                       f"{submitted_by} submitted \"{scenario_name}\". Review its impact and accept or reject it.",
                       link="/scenarios.html")


def on_scenario_decided(db, scenario_name, accepted, decided_by, note=None, decider_user_id=None,
                        creator_user_id=None, **_):
    """HR and the author learn the decision; an accepted scenario can become a workforce plan."""
    verb = "accepted" if accepted else "rejected"
    body = f"{decided_by} {verb} \"{scenario_name}\"." + (f" {note}" if note else "")
    if accepted:
        body += " It can now become a workforce plan."
    recipients = set(users.active_ids_with_role(db, "hr")) | ({creator_user_id} if creator_user_id else set())
    for user_id in sorted(recipients - {decider_user_id}):
        service.notify(db, user_id, f"Scenario {verb}", body, link="/scenarios.html")


def on_workflow_step_assigned(db, instance_id, workflow_name, step_title, requester_name, user_ids, escalated=False, **_):
    """Someone has to decide in a workflow (Module 4, 4.2.2); escalated: nobody decided in time."""
    title = "Overdue: a decision is needed" if escalated else "A decision is needed"
    for user_id in user_ids:
        service.notify(db, user_id, title, f"{workflow_name} of {requester_name}: {step_title}.",
                       link=f"/workflows.html?id={instance_id}")


def on_workflow_message(db, instance_id, title, message, user_ids, **_):
    for user_id in user_ids:
        service.notify(db, user_id, title, message, link=f"/workflows.html?id={instance_id}")


def on_workflow_finished(db, instance_id, workflow_name, status, requester_user_id, actor_user_id=None, **_):
    if requester_user_id != actor_user_id:
        service.notify(db, requester_user_id, f"{workflow_name}: {status}", f"Your request was {status}.",
                       link=f"/workflows.html?id={instance_id}")


def on_workflow_failed(db, instance_id, workflow_name, requester_name, requester_user_id, **_):
    """HR can correct the cause and try again; the requester knows that it takes longer."""
    link = f"/workflows.html?id={instance_id}"
    service.notify(db, requester_user_id, f"{workflow_name}: delayed",
                   "A step could not be carried out. HR has been informed.", link=link)
    for user_id in users.active_ids_with_role(db, "hr"):
        if user_id != requester_user_id:
            service.notify(db, user_id, "A workflow needs your help",
                           f"{workflow_name} of {requester_name} could not be continued.", link=link)


def on_survey_published(db, title, ends_on, user_ids, **_):
    """Everyone who is invited (Module 4, 4.2.4). Nobody is reminded: that would need to know who has not answered."""
    for user_id in user_ids:
        service.notify(db, user_id, "Your opinion counts",
                       f"The anonymous survey \"{title}\" is open until {ends_on:%d %b %Y}.", link="/surveys.html")


def on_award_given(db, campaign_title, category, winner_name, winner_user_id, manager_user_id=None, **_):
    service.notify(db, winner_user_id, "Congratulations, you won an award",
                   f"{campaign_title}: {category}. Your award is on the recognition wall.", link="/recognition.html")
    if manager_user_id and manager_user_id != winner_user_id:
        service.notify(db, manager_user_id, "Someone in your team won an award",
                       f"{winner_name} won {category} ({campaign_title}).", link="/recognition.html")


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
    bus.subscribe("requisition.submitted", on_requisition_submitted)
    bus.subscribe("requisition.decided", on_requisition_decided)
    bus.subscribe("application.submitted", on_application_submitted)
    bus.subscribe("application.stage_changed", on_application_stage_changed)
    bus.subscribe("interview.scheduled", on_interview_scheduled)
    bus.subscribe("candidate.hired", on_candidate_hired)
    bus.subscribe("checklist.created", on_checklist_created)
    bus.subscribe("checklist.task_assigned", on_checklist_task_assigned)
    bus.subscribe("review.completed", on_review_completed)
    bus.subscribe("feedback.requested", on_feedback_requested)
    bus.subscribe("feedback.given", on_feedback_given)
    bus.subscribe("enrollment.requested", on_enrollment_requested)
    bus.subscribe("enrollment.decided", on_enrollment_decided)
    bus.subscribe("workforce_plan.approved", on_workforce_plan_approved)
    bus.subscribe("attrition_model.trained", on_attrition_model_trained)
    bus.subscribe("retention_action.planned", on_retention_action_planned)
    bus.subscribe("role.suggested", on_role_suggested)
    bus.subscribe("scenario.submitted", on_scenario_submitted)
    bus.subscribe("scenario.decided", on_scenario_decided)
    bus.subscribe("workflow.step_assigned", on_workflow_step_assigned)
    bus.subscribe("workflow.message", on_workflow_message)
    bus.subscribe("workflow.finished", on_workflow_finished)
    bus.subscribe("workflow.failed", on_workflow_failed)
    bus.subscribe("survey.published", on_survey_published)
    bus.subscribe("award.given", on_award_given)
