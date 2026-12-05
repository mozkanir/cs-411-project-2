"""General HR requests (FR-CORE-14).

An employee asks HR for something (an employment certificate, a document update, a
fix to a wrong or missing check-in or check-out, …)
and follows the status: open → in progress → completed or rejected. The employee
can cancel a request that HR has not started. Nobody handles their own request.

Events: ``hr_request.submitted`` (HR is notified) and ``hr_request.resolved``
(the employee is notified).
"""

from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.requests import repository as repo
from app.core_hr.requests.models import OPEN_STATUSES, HRRequest, RequestStatus
from app.core_hr.requests.schemas import HRRequestCreate, HRRequestOut
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role

CATEGORY_NAMES = {
    "employment_certificate": "Employment certificate",
    "salary_certificate": "Salary certificate",
    "document_update": "Document update",
    "attendance_correction": "Attendance correction",
    "personal_data": "Personal data change",
    "other": "Other request",
}


def _own(request: HRRequest, user) -> bool:
    return request.employee.user_id == user.id


def _can_handle(user, request: HRRequest) -> bool:
    return user.has_any_role(Role.HR) and not _own(request, user) and request.status in OPEN_STATUSES


def to_out(request: HRRequest, user) -> HRRequestOut:
    return HRRequestOut(
        id=request.id, employee_id=request.employee_id, employee_name=request.employee.full_name,
        employee_no=request.employee.employee_no, category=request.category, subject=request.subject,
        details=request.details, status=request.status, response=request.response,
        handled_by_name=request.handled_by_name, handled_at=request.handled_at, created_at=request.created_at,
        can_handle=_can_handle(user, request),
        can_cancel=_own(request, user) and request.status == RequestStatus.OPEN,
    )


def submit(db: Session, user, data: HRRequestCreate) -> HRRequestOut:
    employee = employees.get_own(db, user)
    if not employee.is_active:
        raise PermissionDenied("Former employees cannot submit HR requests")
    request = repo.add(db, HRRequest(employee_id=employee.id, category=data.category, subject=data.subject,
                                     details=data.details, status=RequestStatus.OPEN))
    audit.record(db, "hr_request.submitted", user, "hr_request", request.id,
                 f"{CATEGORY_NAMES[data.category]}: {data.subject}")
    bus.publish("hr_request.submitted", db=db, request_id=request.id, employee_name=employee.full_name,
                category=CATEGORY_NAMES[data.category], submitter_user_id=user.id)
    db.commit()
    db.refresh(request)
    return to_out(request, user)


def search(db: Session, user, params: PageParams, status: str | None = None, mine: bool = False):
    """HR sees every request; everyone else sees their own."""
    if mine or not user.has_any_role(Role.HR):
        me = employees.viewer_record(db, user)
        if me is None:
            return [], 0
        items, total = repo.search(db, params, status, employee_id=me.id)
    else:
        items, total = repo.search(db, params, status)
    return [to_out(r, user) for r in items], total


def _get(db: Session, user, request_id: int) -> HRRequest:
    request = repo.get(db, request_id)
    if request is None:
        raise NotFound("Request not found")
    if not (_own(request, user) or user.has_any_role(Role.HR)):
        raise PermissionDenied("You can only see your own requests")
    return request


def get(db: Session, user, request_id: int) -> HRRequestOut:
    return to_out(_get(db, user, request_id), user)


def _handled(db: Session, user, request_id: int) -> HRRequest:
    request = _get(db, user, request_id)
    if _own(request, user):
        raise PermissionDenied("Another HR specialist must handle your own request")
    if request.status not in OPEN_STATUSES:
        raise Conflict("This request is already closed")
    return request


def start(db: Session, user, request_id: int) -> HRRequestOut:
    request = _handled(db, user, request_id)
    if request.status != RequestStatus.OPEN:
        raise Conflict("This request is already in progress")
    request.status = RequestStatus.IN_PROGRESS
    request.handled_by_id, request.handled_by_name = user.id, user.full_name
    audit.record(db, "hr_request.started", user, "hr_request", request.id, request.subject)
    db.commit()
    return to_out(request, user)


def resolve(db: Session, user, request_id: int, completed: bool, response: str | None) -> HRRequestOut:
    request = _handled(db, user, request_id)
    if not completed and not response:
        raise ValidationFailed("Tell the employee why the request is rejected")
    request.status = RequestStatus.COMPLETED if completed else RequestStatus.REJECTED
    request.response = response
    request.handled_by_id, request.handled_by_name, request.handled_at = user.id, user.full_name, utcnow()
    audit.record(db, f"hr_request.{request.status}", user, "hr_request", request.id, request.subject)
    bus.publish("hr_request.resolved", db=db, request_id=request.id, user_id=request.employee.user_id,
                subject=request.subject, completed=completed, response=response)
    db.commit()
    return to_out(request, user)


def cancel(db: Session, user, request_id: int) -> HRRequestOut:
    request = _get(db, user, request_id)
    if not _own(request, user):
        raise PermissionDenied("You can only cancel your own requests")
    if request.status != RequestStatus.OPEN:
        raise Conflict("Only requests that HR has not started can be cancelled")
    request.status = RequestStatus.CANCELLED
    audit.record(db, "hr_request.cancelled", user, "hr_request", request.id, request.subject)
    db.commit()
    return to_out(request, user)
