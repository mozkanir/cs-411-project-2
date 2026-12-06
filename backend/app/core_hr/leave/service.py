"""Leave management (FR-CORE-08, FR-CORE-09).

Rules:
- leave is counted in working days (Monday–Friday);
- a request for a paid leave type cannot exceed the available balance
  (entitlement − approved − pending); unpaid leave has no limit;
- requests of one person cannot overlap;
- the employee's manager decides; HR can decide when there is no manager or on
  the manager's behalf; nobody decides on their own request;
- a pending request, or an approved one that has not started, can be cancelled.

Events: ``leave.requested`` (the approver is notified), ``leave.approved`` and
``leave.rejected`` (the employee is notified).
"""

from datetime import date

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.calendar import month_range, overlap, working_days
from app.core_hr.employees import service as employees
from app.core_hr.leave import repository as repo
from app.core_hr.leave.models import LeaveRequest, LeaveStatus, LeaveType
from app.core_hr.leave.schemas import LeaveBalance, LeavePeriod, LeaveRequestCreate, LeaveRequestOut
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role


# ---------- Leave types ----------

def ensure_default_leave_types(db: Session, settings: Settings) -> None:
    """On first start, create the leave types defined in config.yaml (NFR-MOD-01)."""
    if repo.count_types(db):
        return
    for t in settings.leave_types:
        repo.add(db, LeaveType(code=t.code, name=t.name, annual_days=t.annual_days, paid=t.paid))
    db.commit()


def list_types(db: Session, include_inactive: bool = True) -> list[LeaveType]:
    return repo.list_types(db, include_inactive)


def get_type(db: Session, type_id: int) -> LeaveType:
    leave_type = repo.get_type(db, type_id)
    if leave_type is None:
        raise NotFound("Leave type not found")
    return leave_type


def create_type(db: Session, actor, code: str, name: str, annual_days: int, paid: bool) -> LeaveType:
    if repo.get_type_by_code(db, code):
        raise Conflict(f"The leave type code '{code}' is already used")
    leave_type = repo.add(db, LeaveType(code=code, name=name, annual_days=annual_days, paid=paid))
    audit.record(db, "leave_type.created", actor, "leave_type", leave_type.id, f"{code}: {annual_days} days")
    db.commit()
    return leave_type


def update_type(db: Session, actor, type_id: int, changes: dict) -> LeaveType:
    leave_type = get_type(db, type_id)
    changed = [f for f, v in changes.items() if v is not None and getattr(leave_type, f) != v]
    for field in changed:
        setattr(leave_type, field, changes[field])
    if changed:
        audit.record(db, "leave_type.updated", actor, "leave_type", leave_type.id, f"changed {', '.join(changed)}")
        db.commit()
    return leave_type


# ---------- Balances ----------

def _balance(db: Session, employee_id: int, leave_type: LeaveType, year: int,
             exclude_id: int | None = None) -> LeaveBalance:
    used = pending = 0
    for r in repo.in_year(db, employee_id, year):
        if r.leave_type_id != leave_type.id or r.id == exclude_id:
            continue
        if r.status == LeaveStatus.APPROVED:
            used += r.days
        else:
            pending += r.days
    available = leave_type.annual_days - used - pending if leave_type.paid else None
    return LeaveBalance(leave_type_id=leave_type.id, code=leave_type.code, name=leave_type.name,
                        paid=leave_type.paid, entitlement=leave_type.annual_days, used=used,
                        pending=pending, available=available)


def balances(db: Session, user, employee_id: int, year: int) -> list[LeaveBalance]:
    employee = employees.get_for(db, user, employee_id)
    return [_balance(db, employee.id, t, year) for t in repo.list_types(db, include_inactive=False)]


def unpaid_leave_days(db: Session, employee_id: int, year: int, month: int) -> int:
    """Approved unpaid leave days that fall in a month; used by payroll."""
    first, last = month_range(year, month)
    days = 0
    for r in repo.in_year(db, employee_id, year, statuses=(LeaveStatus.APPROVED,)):
        if not r.leave_type.paid:
            common = overlap(r.start_date, r.end_date, first, last)
            if common:
                days += working_days(*common)
    return days


def unpaid_days_by_employee(db: Session, year: int, month: int) -> dict[int, int]:
    """Approved unpaid leave days of every employee in a month, in one query; used by the payroll run."""
    first, last = month_range(year, month)
    totals: dict[int, int] = {}
    for r in repo.approved_unpaid_between(db, first, last):
        common = overlap(r.start_date, r.end_date, first, last)
        totals[r.employee_id] = totals.get(r.employee_id, 0) + working_days(*common)
    return totals


def approved_between(db: Session, start: date, end: date) -> list[LeavePeriod]:
    """Approved leave of every employee that overlaps the period, in one query (Module 3)."""
    return [LeavePeriod(employee_id=eid, leave_type_code=code, paid=paid, start_date=first, end_date=last)
            for eid, code, paid, first, last in repo.approved_between(db, start, end)]


# ---------- Requests ----------

def _can_decide(user, me, request: LeaveRequest) -> bool:
    if request.status != LeaveStatus.PENDING or request.employee.user_id == user.id:
        return False
    return user.has_any_role(Role.HR) or (me is not None and request.employee.manager_id == me.id)


def _can_cancel(user, request: LeaveRequest) -> bool:
    if request.employee.user_id != user.id:
        return False
    return request.status == LeaveStatus.PENDING or (
        request.status == LeaveStatus.APPROVED and request.start_date > date.today())


def to_out(request: LeaveRequest, user=None, me=None) -> LeaveRequestOut:
    return LeaveRequestOut(
        id=request.id, employee_id=request.employee_id, employee_name=request.employee.full_name,
        leave_type_id=request.leave_type_id, leave_type_name=request.leave_type.name, paid=request.leave_type.paid,
        start_date=request.start_date, end_date=request.end_date, days=request.days, reason=request.reason,
        status=request.status, decided_by_name=request.decided_by_name, decided_at=request.decided_at,
        decision_note=request.decision_note, created_at=request.created_at,
        can_decide=bool(user) and _can_decide(user, me, request),
        can_cancel=bool(user) and _can_cancel(user, request),
    )


def submit(db: Session, user, data: LeaveRequestCreate) -> LeaveRequestOut:
    employee = employees.get_own(db, user)
    if not employee.is_active:
        raise PermissionDenied("Former employees cannot request leave")
    leave_type = get_type(db, data.leave_type_id)
    if not leave_type.is_active:
        raise ValidationFailed("This leave type is no longer offered")
    if data.start_date < employee.hire_date:
        raise ValidationFailed("Leave cannot start before your hire date")

    days = working_days(data.start_date, data.end_date)
    if days == 0:
        raise ValidationFailed("The selected dates fall on a weekend")
    if repo.overlapping(db, employee.id, data.start_date, data.end_date):
        raise Conflict("You already have a request for some of these days")
    balance = _balance(db, employee.id, leave_type, data.start_date.year)
    if balance.available is not None and days > balance.available:
        raise ValidationFailed(
            f"Not enough {leave_type.name.lower()} balance: you asked for {days} days but {balance.available} are available")

    request = repo.add(db, LeaveRequest(employee_id=employee.id, leave_type_id=leave_type.id,
                                        start_date=data.start_date, end_date=data.end_date, days=days,
                                        reason=data.reason, status=LeaveStatus.PENDING))
    audit.record(db, "leave.requested", user, "leave_request", request.id,
                 f"{leave_type.code} {data.start_date}..{data.end_date} ({days} days)")
    manager = employee.manager
    bus.publish("leave.requested", db=db, request_id=request.id, employee_name=employee.full_name,
                leave_type=leave_type.name, days=days,
                approver_user_id=manager.user_id if manager and manager.is_active else None)
    db.commit()
    db.refresh(request)
    return to_out(request, user, employee)


def search(db: Session, user, params: PageParams, status=None, employee_id=None, mine=False):
    """HR and payroll see every request; others see their own and their direct reports'."""
    me = employees.viewer_record(db, user)
    if mine:
        if me is None:
            return [], 0
        items, total = repo.search(db, params, status, employee_id=me.id)
    elif user.has_any_role(Role.HR, Role.PAYROLL):
        items, total = repo.search(db, params, status, employee_id)
    else:
        if me is None:
            return [], 0
        items, total = repo.search(db, params, status, employee_id, manager_id=me.id, own_id=me.id)
    return [to_out(r, user, me) for r in items], total


def _get(db: Session, request_id: int) -> LeaveRequest:
    request = repo.get(db, request_id)
    if request is None:
        raise NotFound("Leave request not found")
    return request


def decide(db: Session, user, request_id: int, approve: bool, note: str | None) -> LeaveRequestOut:
    request = _get(db, request_id)
    me = employees.viewer_record(db, user)
    if request.status != LeaveStatus.PENDING:
        raise Conflict("This request has already been decided")
    if not _can_decide(user, me, request):
        raise PermissionDenied("Only the employee's manager or HR can decide on this request")
    if approve:
        # The balance may have changed since the request was made.
        balance = _balance(db, request.employee_id, request.leave_type, request.start_date.year, exclude_id=request.id)
        if balance.available is not None and request.days > balance.available:
            raise ValidationFailed(f"Not enough balance: {balance.available} days available")

    request.status = LeaveStatus.APPROVED if approve else LeaveStatus.REJECTED
    request.decided_by_id, request.decided_by_name = user.id, user.full_name
    request.decided_at, request.decision_note = utcnow(), note
    event = "leave.approved" if approve else "leave.rejected"
    audit.record(db, event, user, "leave_request", request.id, note)
    bus.publish(event, db=db, request_id=request.id, user_id=request.employee.user_id,
                employee_id=request.employee_id, leave_type=request.leave_type.name,
                start_date=request.start_date, end_date=request.end_date, note=note)
    db.commit()
    return to_out(request, user, me)


def cancel(db: Session, user, request_id: int) -> LeaveRequestOut:
    request = _get(db, request_id)
    if request.employee.user_id != user.id:
        raise PermissionDenied("You can only cancel your own requests")
    if not _can_cancel(user, request):
        raise Conflict("Only pending requests, or approved leave that has not started, can be cancelled")
    request.status = LeaveStatus.CANCELLED
    audit.record(db, "leave.cancelled", user, "leave_request", request.id)
    db.commit()
    return to_out(request, user, employees.viewer_record(db, user))


# ---------- Team view (FR-CORE-15) ----------

def on_leave_today(db: Session, employee_ids: list[int]) -> dict[int, str]:
    """Who is on approved leave today, with the leave type name."""
    return {r.employee_id: r.leave_type.name for r in repo.on_leave(db, employee_ids, date.today())}


def pending_by_employee(db: Session, employee_ids: list[int]) -> dict[int, int]:
    return repo.pending_counts(db, employee_ids)
