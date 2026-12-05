"""Onboarding & offboarding (FR-TAL-07, FR-TAL-08, AD-10).

A checklist is created automatically from a template when Core HR publishes
``employee.hired`` or ``employee.terminated`` (see ``handlers.py``); HR can also create
one by hand. Each task is due relative to the hire or termination date and goes to:

- ``employee``: the new employee (in offboarding, the manager: the person has left);
- ``manager``: the employee's manager (the HR pool when there is none);
- ``hr``: the HR pool – any HR user can complete it;
- ``it``: the IT pool – administrators (IT, see stakeholders) or HR; these are the tasks
  that grant or revoke system access.

Events: ``checklist.created`` (HR is notified) and ``checklist.task_assigned`` (the
assignee is notified).
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.platform.users import service as users
from app.talent.onboarding import repository as repo
from app.talent.onboarding.models import (
    Checklist,
    ChecklistKind,
    ChecklistTask,
    ChecklistTemplate,
    Responsible,
    TemplateTask,
)
from app.talent.onboarding.schemas import (
    ChecklistDetail,
    ChecklistOut,
    OnboardingSummary,
    TaskOut,
    TemplateIn,
    TemplateOut,
    TemplateTaskOut,
)

DEFAULT_TEMPLATES = {
    ChecklistKind.ONBOARDING: ("Standard onboarding", [
        ("Prepare the employment contract and personnel file", Responsible.HR, -3),
        ("Create the email and system accounts", Responsible.IT, -2),
        ("Prepare the laptop and equipment", Responsible.IT, -1),
        ("Plan the first week and choose a buddy", Responsible.MANAGER, -1),
        ("Grant access to the team's tools", Responsible.IT, 0),
        ("Register for payroll and social security", Responsible.HR, 0),
        ("Welcome session: company policies and benefits", Responsible.HR, 1),
        ("Complete phone, address and IBAN in My profile", Responsible.EMPLOYEE, 1),
        ("First one-to-one meeting", Responsible.MANAGER, 1),
        ("Read the employee handbook", Responsible.EMPLOYEE, 3),
        ("Complete the security awareness training", Responsible.EMPLOYEE, 7),
        ("Agree on 30-60-90 day goals", Responsible.MANAGER, 14),
    ]),
    ChecklistKind.OFFBOARDING: ("Standard offboarding", [
        ("Plan the knowledge handover", Responsible.MANAGER, -5),
        ("Exit interview", Responsible.HR, -1),
        ("Reassign ongoing work and direct reports", Responsible.MANAGER, -1),
        ("Revoke system and building access", Responsible.IT, 0),
        ("Collect the laptop, badge and equipment", Responsible.IT, 0),
        ("Final payroll and leave balance settlement", Responsible.HR, 5),
        ("Issue the employment certificate", Responsible.HR, 7),
        ("Archive the mailbox and files", Responsible.IT, 7),
    ]),
}


def ensure_default_templates(db: Session) -> None:
    """Create the two default templates on the first start (FR-TAL-07)."""
    if repo.count_templates(db):
        return
    for kind, (name, tasks) in DEFAULT_TEMPLATES.items():
        repo.add(db, ChecklistTemplate(kind=kind, name=name, tasks=[
            TemplateTask(title=title, responsible=resp, due_offset_days=offset, position=i)
            for i, (title, resp, offset) in enumerate(tasks)]))
    db.commit()


# ---------- Templates ----------

def _template_out(db: Session, template: ChecklistTemplate) -> TemplateOut:
    department = organization.get_department(db, template.department_id) if template.department_id else None
    return TemplateOut(id=template.id, kind=template.kind, name=template.name, department_id=template.department_id,
                       department_name=department.name if department else None, is_active=template.is_active,
                       tasks=[TemplateTaskOut.model_validate(t) for t in template.tasks])


def list_templates(db: Session) -> list[TemplateOut]:
    return [_template_out(db, t) for t in repo.templates(db)]


def _check_unique(db: Session, data: TemplateIn, exclude_id: int | None = None) -> None:
    if data.department_id is not None:
        organization.get_department(db, data.department_id)
    if data.is_active:
        clash = next((t for t in repo.templates(db) if t.kind == data.kind and t.is_active and t.id != exclude_id
                      and t.department_id == data.department_id), None)
        if clash:
            raise Conflict(f'"{clash.name}" is already the active {data.kind} template for this department')


def _tasks(data: TemplateIn) -> list[TemplateTask]:
    return [TemplateTask(title=t.title, responsible=t.responsible, due_offset_days=t.due_offset_days, position=i)
            for i, t in enumerate(data.tasks)]


def create_template(db: Session, actor, data: TemplateIn) -> TemplateOut:
    _check_unique(db, data)
    template = repo.add(db, ChecklistTemplate(kind=data.kind, name=data.name, department_id=data.department_id,
                                              is_active=data.is_active, tasks=_tasks(data)))
    audit.record(db, "checklist_template.created", actor, "checklist_template", template.id, template.name)
    db.commit()
    return _template_out(db, template)


def replace_template(db: Session, actor, template_id: int, data: TemplateIn) -> TemplateOut:
    template = repo.get_template(db, template_id)
    if template is None:
        raise NotFound("Template not found")
    _check_unique(db, data, template.id)
    template.kind, template.name = data.kind, data.name
    template.department_id, template.is_active = data.department_id, data.is_active
    template.tasks = _tasks(data)  # existing checklists keep their own copy of the tasks
    audit.record(db, "checklist_template.updated", actor, "checklist_template", template.id, template.name)
    db.commit()
    db.refresh(template)
    return _template_out(db, template)


# ---------- Creating checklists ----------

def _assignee(kind: str, responsible: str, employee, manager) -> int | None:
    if responsible == Responsible.EMPLOYEE:
        if kind == ChecklistKind.ONBOARDING:
            return employee.user_id
        return manager.user_id if manager else None  # a former employee cannot sign in
    if responsible == Responsible.MANAGER:
        return manager.user_id if manager else None  # unassigned: the HR pool takes it
    return None  # HR and IT pools


def create_for_employee(db: Session, actor, employee_id: int, kind: str, start: date | None = None) -> Checklist:
    """Create a checklist from the matching template, inside the caller's transaction."""
    employee = employees.get(db, employee_id)
    if repo.open_checklist(db, employee.id, kind):
        raise Conflict(f"{employee.full_name} already has an open {kind} checklist")
    template = repo.template_for(db, kind, employee.department_id)
    if template is None or not template.tasks:
        raise NotFound(f"There is no active {kind} template")
    if start is None:
        start = employee.hire_date if kind == ChecklistKind.ONBOARDING else (employee.termination_date or date.today())
    manager = employees.get(db, employee.manager_id) if employee.manager_id else None

    checklist = repo.add(db, Checklist(employee_id=employee.id, employee_name=employee.full_name,
                                       department_name=employee.department.name, kind=kind,
                                       template_name=template.name, start_date=start))
    for item in template.tasks:
        task = repo.add(db, ChecklistTask(
            checklist_id=checklist.id, title=item.title, responsible=item.responsible,
            assignee_user_id=_assignee(kind, item.responsible, employee, manager),
            due_date=start + timedelta(days=item.due_offset_days)))
        if task.assignee_user_id:
            bus.publish("checklist.task_assigned", db=db, actor=actor, task_id=task.id, title=task.title,
                        assignee_user_id=task.assignee_user_id, due_date=task.due_date,
                        employee_name=employee.full_name, kind=kind)
    audit.record(db, f"checklist.{kind}_created", actor, "employee", employee.id, template.name)
    bus.publish("checklist.created", db=db, actor=actor, checklist_id=checklist.id, kind=kind,
                employee_name=employee.full_name, start_date=start)
    db.flush()
    db.refresh(checklist)
    return checklist


def create_manually(db: Session, actor, employee_id: int, kind: str, start: date | None) -> ChecklistDetail:
    """HR creates a checklist by hand, e.g. when the automatic one failed (AD-10 trade-off)."""
    employee = employees.get(db, employee_id)
    if kind == ChecklistKind.ONBOARDING and not employee.is_active:
        raise ValidationFailed("A former employee cannot be onboarded")
    checklist = create_for_employee(db, actor, employee.id, kind, start)
    db.commit()
    return _detail(db, actor, checklist)


# ---------- Reading ----------

def _pools(user) -> list[str]:
    pools = []
    if user.has_any_role(Role.HR):
        pools += [Responsible.HR, Responsible.IT, Responsible.MANAGER, Responsible.EMPLOYEE]
    elif user.has_any_role(Role.ADMIN):
        pools.append(Responsible.IT)
    return pools


def _can_complete(user, task: ChecklistTask) -> bool:
    if task.assignee_user_id == user.id or user.has_any_role(Role.HR):
        return True
    return task.assignee_user_id is None and task.responsible == Responsible.IT and user.has_any_role(Role.ADMIN)


def _task_out(user, task: ChecklistTask, names: dict[int, str], today: date) -> TaskOut:
    return TaskOut(
        id=task.id, checklist_id=task.checklist_id, employee_name=task.checklist.employee_name,
        kind=task.checklist.kind, title=task.title, responsible=task.responsible,
        assignee_name=names.get(task.assignee_user_id) if task.assignee_user_id else None,
        due_date=task.due_date, overdue=task.completed_at is None and task.due_date < today,
        completed_at=task.completed_at, completed_by_name=task.completed_by_name,
        can_complete=_can_complete(user, task) and task.completed_at is None)


def _out(checklist: Checklist, today: date) -> ChecklistOut:
    done = sum(1 for t in checklist.tasks if t.completed_at)
    total = len(checklist.tasks)
    return ChecklistOut(
        id=checklist.id, employee_id=checklist.employee_id, employee_name=checklist.employee_name,
        department_name=checklist.department_name, kind=checklist.kind, template_name=checklist.template_name,
        start_date=checklist.start_date, completed_at=checklist.completed_at, done=done, total=total,
        overdue=sum(1 for t in checklist.tasks if not t.completed_at and t.due_date < today),
        progress=round(100 * done / total) if total else 100)


def _names(db: Session, tasks) -> dict[int, str]:
    ids = {t.assignee_user_id for t in tasks if t.assignee_user_id}
    return {i: users.get(db, i).full_name for i in ids}


def _detail(db: Session, user, checklist: Checklist) -> ChecklistDetail:
    today = date.today()
    names = _names(db, checklist.tasks)
    return ChecklistDetail(**_out(checklist, today).model_dump(),
                           tasks=[_task_out(user, t, names, today) for t in checklist.tasks])


def _visible_employee_ids(db: Session, user) -> list[int] | None:
    """HR sees every checklist; a manager sees their direct reports' and their own."""
    if user.has_any_role(Role.HR):
        return None
    me = employees.viewer_record(db, user)
    if me is None:
        return []
    return [me.id, *[e.id for e in employees.direct_reports(db, me)]]


def list_checklists(db: Session, user, params: PageParams, kind: str | None = None, status: str | None = None):
    items, total = repo.search_checklists(db, params, kind, status, _visible_employee_ids(db, user))
    today = date.today()
    return [_out(c, today) for c in items], total


def get_checklist(db: Session, user, checklist_id: int) -> ChecklistDetail:
    checklist = repo.get_checklist(db, checklist_id)
    if checklist is None:
        raise NotFound("Checklist not found")
    visible = _visible_employee_ids(db, user)
    involved = any(_can_complete(user, t) for t in checklist.tasks)
    if visible is not None and checklist.employee_id not in visible and not involved:
        raise PermissionDenied("You can only see checklists you are involved in")
    return _detail(db, user, checklist)


def my_tasks(db: Session, user, include_done: bool = False) -> list[TaskOut]:
    """Tasks the user can complete: their own plus the pools they belong to (HR, IT)."""
    tasks = repo.tasks_for(db, user.id, _pools(user), include_done)
    names, today = _names(db, tasks), date.today()
    return [_task_out(user, t, names, today) for t in tasks]


def summary(db: Session) -> OnboardingSummary:
    open_items, _ = repo.search_checklists(db, PageParams(page=1, size=1000), status="open")
    return OnboardingSummary(
        open_onboarding=sum(1 for c in open_items if c.kind == ChecklistKind.ONBOARDING),
        open_offboarding=sum(1 for c in open_items if c.kind == ChecklistKind.OFFBOARDING),
        overdue_tasks=repo.overdue_count(db, date.today()))


# ---------- Completing tasks ----------

def set_done(db: Session, user, task_id: int, done: bool) -> TaskOut:
    task = repo.get_task(db, task_id)
    if task is None:
        raise NotFound("Task not found")
    if not _can_complete(user, task):
        raise PermissionDenied("This task is assigned to someone else")
    if done == (task.completed_at is not None):
        raise Conflict("The task is already " + ("completed" if done else "open"))
    task.completed_at = utcnow() if done else None
    task.completed_by_name = user.full_name if done else None
    checklist = task.checklist
    db.flush()
    finished = all(t.completed_at for t in checklist.tasks)
    checklist.completed_at = utcnow() if finished else None
    audit.record(db, "checklist.task_" + ("completed" if done else "reopened"), user, "employee",
                 checklist.employee_id, task.title)
    db.commit()
    return _task_out(user, task, _names(db, [task]), date.today())
