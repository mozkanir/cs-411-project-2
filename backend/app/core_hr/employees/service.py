"""Employee records (FR-CORE-01, FR-CORE-02, FR-CORE-03, FR-CORE-05) and their privacy rules.

Privacy (NFR-PRV-01…04):
- National ID, IBAN and salary are encrypted in the database (column type, see models).
- Profiles show National ID and IBAN masked; the full values come from a separate call
  that only HR, payroll and the employee can make, and every such view is audited.
- HR and payroll can see every employee. Anyone else sees only their own record and
  the records of their direct reports.

Events: ``employee.hired``, ``employee.terminated`` and ``employee.manager_changed``.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.employees import repository as repo
from app.core_hr.employees.models import (
    Contract,
    Employee,
    EmployeeDocument,
    EmploymentStatus,
    JobHistory,
    Qualification,
)
from app.core_hr.employees.schemas import (
    ContractCreate,
    ContractOut,
    EmployeeCreate,
    EmployeeOut,
    EmployeeSummary,
    JobHistoryOut,
    PersonNode,
    PersonRef,
    QualificationCreate,
    SensitiveData,
    WorkforceRecord,
)
from app.core_hr.organization import service as organization
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.privacy import mask
from app.platform.roles import Role
from app.platform.users import service as users

SEE_ALL_ROLES = (Role.HR, Role.PAYROLL)
SENSITIVE_FIELDS = {"national_id", "iban"}
ALLOWED_DOCUMENT_TYPES = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


# ---------- Access rules (NFR-PRV-04) ----------

def viewer_record(db: Session, user) -> Employee | None:
    """The employee record of the signed-in user, if they have one."""
    return repo.get_by_user(db, user.id)


def _is_self(user, employee: Employee) -> bool:
    return employee.user_id == user.id


def can_view(db: Session, user, employee: Employee) -> bool:
    if user.has_any_role(*SEE_ALL_ROLES) or _is_self(user, employee):
        return True
    me = viewer_record(db, user)
    return me is not None and employee.manager_id == me.id


def _require_view(db: Session, user, employee: Employee) -> None:
    if not can_view(db, user, employee):
        raise PermissionDenied("You can only see your own record and the records of your direct reports")


def _require_hr_or_self(user, employee: Employee, allow_payroll: bool = False) -> None:
    roles = (Role.HR, Role.PAYROLL) if allow_payroll else (Role.HR,)
    if not (user.has_any_role(*roles) or _is_self(user, employee)):
        raise PermissionDenied("You do not have permission to see this information")


# ---------- Mapping ----------

def to_summary(employee: Employee) -> EmployeeSummary:
    return EmployeeSummary(
        id=employee.id, employee_no=employee.employee_no, full_name=employee.full_name, email=employee.email,
        department_id=employee.department_id, department_name=employee.department.name,
        position_id=employee.position_id, position_title=employee.position.title,
        manager_id=employee.manager_id, manager_name=employee.manager.full_name if employee.manager else None,
        hire_date=employee.hire_date, status=employee.status,
    )


def to_out(db: Session, employee: Employee) -> EmployeeOut:
    return EmployeeOut(
        **to_summary(employee).model_dump(),
        user_id=employee.user_id, first_name=employee.first_name, last_name=employee.last_name,
        phone=employee.phone, address=employee.address, birth_date=employee.birth_date,
        national_id_masked=mask(employee.national_id), iban_masked=mask(employee.iban),
        termination_date=employee.termination_date, termination_reason=employee.termination_reason,
        direct_reports=repo.count_direct_reports(db, employee.id),
    )


# ---------- Reading ----------

def get(db: Session, employee_id: int) -> Employee:
    employee = repo.get(db, employee_id)
    if employee is None:
        raise NotFound("Employee not found")
    return employee


def get_for(db: Session, user, employee_id: int) -> Employee:
    employee = get(db, employee_id)
    _require_view(db, user, employee)
    return employee


def get_own(db: Session, user) -> Employee:
    employee = viewer_record(db, user)
    if employee is None:
        raise NotFound("You do not have an employee record")
    return employee


def search(db: Session, user, params: PageParams, query=None, department_id=None, status=None):
    visible_to = None
    if not user.has_any_role(*SEE_ALL_ROLES):
        me = viewer_record(db, user)
        if me is None:
            return [], 0
        visible_to = me.id
    items, total = repo.search(db, params, query, department_id, status, visible_to)
    return [to_summary(e) for e in items], total


def direct_reports(db: Session, employee: Employee) -> list[Employee]:
    return repo.direct_reports(db, employee.id)


def sensitive_data(db: Session, user, employee_id: int) -> SensitiveData:
    """Full National ID and IBAN. Every view is audited (NFR-PRV-02)."""
    employee = get(db, employee_id)
    _require_hr_or_self(user, employee, allow_payroll=True)
    audit.record(db, "employee.sensitive_viewed", user, "employee", employee.id, "national ID and IBAN")
    db.commit()
    return SensitiveData(national_id=employee.national_id, iban=employee.iban)


def people_chart(db: Session) -> list[PersonNode]:
    """The reporting hierarchy of active employees (FR-CORE-05)."""
    employees = repo.list_active(db)
    nodes = {
        e.id: PersonNode(id=e.id, full_name=e.full_name, position_title=e.position.title,
                         department_name=e.department.name, reports=[])
        for e in sorted(employees, key=lambda e: e.full_name)
    }
    roots = []
    for e in sorted(employees, key=lambda e: e.full_name):
        manager = nodes.get(e.manager_id)
        (manager.reports if manager else roots).append(nodes[e.id])
    return roots


def employed_in(db: Session, start: date, end: date) -> list[Employee]:
    """Everyone who worked at least one day in the period; used by payroll."""
    return repo.employed_between(db, start, end)


def workforce(db: Session, start: date, end: date) -> list[WorkforceRecord]:
    """Employment facts of everyone who worked between ``start`` and ``end``, in one query.

    Used by Module 3 (analytics); names, contact data and sensitive fields are not included.
    """
    return [WorkforceRecord(**row._mapping) for row in repo.workforce_between(db, start, end)]


def career_moves(db: Session) -> dict[int, list[date]]:
    """Days on which each person's pay or job changed after the hire: new contracts (raises) and job
    changes, oldest first. Only dates, never salaries (Module 3: years since the last progress)."""
    hired = {r.id: r.hire_date for r in repo.workforce_between(db, date.min, date.max)}
    moves: dict[int, set[date]] = {}
    for employee_id, day in [*repo.contract_starts(db), *repo.job_changes(db)]:
        if employee_id in hired and day > hired[employee_id]:
            moves.setdefault(employee_id, set()).add(day)
    return {employee_id: sorted(days) for employee_id, days in moves.items()}


def directory(db: Session, ids) -> dict[int, PersonRef]:
    """Name, number, job and sign-in account of the given employees, in one query. For pages that
    already decided the viewer may see these people (Module 3: retention lists)."""
    return {e.id: PersonRef(id=e.id, full_name=e.full_name, employee_no=e.employee_no,
                            position_title=e.position.title, department_name=e.department.name,
                            user_id=e.user_id, manager_id=e.manager_id) for e in repo.by_ids(db, ids)} if ids else {}


def contracts_in(db: Session, start: date, end: date) -> dict[int, list[Contract]]:
    """Contracts valid at some point in the period, per employee (oldest first); used by payroll."""
    result: dict[int, list[Contract]] = {}
    for contract in repo.contracts_overlapping(db, start, end):
        result.setdefault(contract.employee_id, []).append(contract)
    return result


# ---------- Validation helpers ----------

def _check_seat(db: Session, position, employee_id: int | None = None) -> None:
    """A position cannot hold more active employees than its planned headcount."""
    filled = repo.count_active_by_position(db).get(position.id, 0)
    if employee_id is not None:
        current = repo.get(db, employee_id)
        if current and current.position_id == position.id and current.is_active:
            filled -= 1
    if filled >= position.planned_headcount:
        raise Conflict(f"'{position.title}' has no open seats; increase its planned headcount first")


def _check_manager(db: Session, employee_id: int | None, manager_id: int | None) -> Employee | None:
    if manager_id is None:
        return None
    manager = repo.get(db, manager_id)
    if manager is None or not manager.is_active:
        raise ValidationFailed("The manager must be an active employee")
    # Walk up the reporting line: reaching the employee would create a loop.
    current = manager
    while current is not None:
        if current.id == employee_id:
            raise ValidationFailed("An employee cannot report to themselves or to one of their reports")
        current = current.manager
    return manager


def _open_history(db: Session, employee: Employee, start: date, reason: str) -> None:
    repo.add(db, JobHistory(
        employee_id=employee.id, department_id=employee.department_id, position_id=employee.position_id,
        manager_id=employee.manager_id, start_date=start, reason=reason,
    ))


def _close_history(db: Session, employee: Employee, end: date) -> JobHistory | None:
    row = repo.open_job_history(db, employee.id)
    if row is not None:
        row.end_date = end
    return row


def _publish(event: str, db: Session, actor, employee: Employee, manager: Employee | None = None) -> None:
    manager = manager or employee.manager
    bus.publish(event, db=db, actor=actor, employee_id=employee.id, user_id=employee.user_id,
                full_name=employee.full_name, manager_user_id=manager.user_id if manager else None)


# ---------- Hiring, changes, termination ----------

def create_employee(db: Session, settings: Settings, actor, data: EmployeeCreate):
    position = organization.get_position(db, data.position_id)
    _check_seat(db, position)
    manager = _check_manager(db, None, data.manager_id)
    if data.birth_date and data.hire_date <= data.birth_date:
        raise ValidationFailed("The hire date must be after the birth date")

    user, password = users.provision_employee_account(db, settings, actor, data.email,
                                                      f"{data.first_name} {data.last_name}")
    if repo.get_by_user(db, user.id):
        raise Conflict("This person already has an employee record")

    fields = data.model_dump(exclude={"position_id"})
    employee = repo.add(db, Employee(**fields, user_id=user.id, position_id=position.id,
                                     department_id=position.department_id))
    employee.employee_no = f"E{employee.id:05d}"
    _open_history(db, employee, data.hire_date, "Hired")
    audit.record(db, "employee.created", actor, "employee", employee.id,
                 f"{employee.employee_no} {employee.full_name} as {position.title}")
    _publish("employee.hired", db, actor, employee, manager)
    db.commit()
    db.refresh(employee)
    return employee, password


def update_employee(db: Session, actor, employee_id: int, changes: dict) -> Employee:
    employee = get(db, employee_id)
    change_date = changes.pop("change_date", None) or date.today()
    if not employee.is_active and changes:
        raise Conflict("A former employee's record cannot be changed")

    new_position = None
    if changes.get("position_id") not in (None, employee.position_id):
        new_position = organization.get_position(db, changes["position_id"])
        _check_seat(db, new_position, employee.id)
    changes.pop("position_id", None)

    manager_changed = "manager_id" in changes and changes["manager_id"] != employee.manager_id
    new_manager = _check_manager(db, employee.id, changes["manager_id"]) if manager_changed else None
    if not manager_changed:
        changes.pop("manager_id", None)

    birth = changes.get("birth_date", employee.birth_date)
    if birth and employee.hire_date <= birth:
        raise ValidationFailed("The hire date must be after the birth date")

    changed = [field for field, value in changes.items() if getattr(employee, field) != value]
    for field in changed:
        setattr(employee, field, changes[field])

    # Job history: a new row whenever the position, department or manager changes (FR-CORE-02).
    if new_position or manager_changed:
        current = repo.open_job_history(db, employee.id)
        if current and change_date < current.start_date:
            raise ValidationFailed("The change date cannot be before the start of the current job")
        if new_position:
            reason = ("Transfer" if new_position.department_id != employee.department_id else "Position change")
            employee.position_id = new_position.id
            employee.department_id = new_position.department_id
            changed.append("position")
        else:
            reason = "Manager change"
        if current and current.start_date == change_date:
            db.delete(current)  # the same day: replace the row instead of keeping a zero-length period
        else:
            _close_history(db, employee, change_date - timedelta(days=1))
        db.flush()
        db.expire(employee, ["position", "department", "manager"])
        _open_history(db, employee, change_date, reason)

    if changed:
        plain = [f for f in changed if f not in SENSITIVE_FIELDS]
        if plain:
            audit.record(db, "employee.updated", actor, "employee", employee.id, f"changed {', '.join(plain)}")
        sensitive = [f for f in changed if f in SENSITIVE_FIELDS]
        if sensitive:  # values are never written to the log
            audit.record(db, "employee.sensitive_updated", actor, "employee", employee.id,
                         f"changed {', '.join(sensitive)}")
        if manager_changed:
            _publish("employee.manager_changed", db, actor, employee, new_manager)
        db.commit()
        db.refresh(employee)
    return employee


def update_own(db: Session, user, changes: dict) -> Employee:
    """Employees keep their phone, address and IBAN up to date themselves (FR-CORE-13)."""
    employee = get_own(db, user)
    if not employee.is_active:
        raise PermissionDenied("Former employees cannot change their record")
    allowed = {k: v for k, v in changes.items() if k in {"phone", "address", "iban"}}
    return update_employee(db, user, employee.id, allowed)


def terminate(db: Session, actor, employee_id: int, termination_date: date, reason: str) -> Employee:
    employee = get(db, employee_id)
    if not employee.is_active:
        raise Conflict("This employee has already left")
    if termination_date < employee.hire_date:
        raise ValidationFailed("The termination date cannot be before the hire date")
    if repo.count_direct_reports(db, employee.id):
        raise Conflict("Assign this employee's direct reports to another manager first")

    employee.status = EmploymentStatus.TERMINATED
    employee.termination_date = termination_date
    employee.termination_reason = reason
    _close_history(db, employee, termination_date)
    for contract in repo.contracts(db, employee.id):
        if contract.end_date is None or contract.end_date > termination_date:
            contract.end_date = max(termination_date, contract.start_date)
    audit.record(db, "employee.terminated", actor, "employee", employee.id, f"on {termination_date}: {reason}")
    _publish("employee.terminated", db, actor, employee)  # the account module blocks sign-in
    db.commit()
    return employee


def job_history(db: Session, user, employee_id: int) -> list[JobHistoryOut]:
    employee = get_for(db, user, employee_id)
    names = {}
    out = []
    for row in repo.job_history(db, employee.id):
        if row.manager_id and row.manager_id not in names:
            names[row.manager_id] = get(db, row.manager_id).full_name
        out.append(JobHistoryOut(
            id=row.id, department_id=row.department_id, department_name=row.department.name,
            position_id=row.position_id, position_title=row.position.title, manager_id=row.manager_id,
            manager_name=names.get(row.manager_id), start_date=row.start_date, end_date=row.end_date,
            reason=row.reason,
        ))
    return out


# ---------- Contracts (salary is sensitive) ----------

def _contract_out(contract: Contract, today: date) -> ContractOut:
    current = contract.start_date <= today and (contract.end_date is None or contract.end_date >= today)
    return ContractOut(id=contract.id, contract_type=contract.contract_type, start_date=contract.start_date,
                       end_date=contract.end_date, salary=Decimal(contract.salary), is_current=current)


def contracts(db: Session, user, employee_id: int) -> list[ContractOut]:
    employee = get(db, employee_id)
    _require_hr_or_self(user, employee, allow_payroll=True)
    audit.record(db, "employee.contracts_viewed", user, "employee", employee.id, "contracts with salary")
    db.commit()
    today = date.today()
    return [_contract_out(c, today) for c in repo.contracts(db, employee.id)]


def add_contract(db: Session, actor, employee_id: int, data: ContractCreate) -> ContractOut:
    employee = get(db, employee_id)
    if not employee.is_active:
        raise Conflict("A former employee cannot get a new contract")
    if data.start_date < employee.hire_date:
        raise ValidationFailed("A contract cannot start before the hire date")
    existing = repo.contracts(db, employee.id)
    if existing and data.start_date <= existing[0].start_date:
        raise ValidationFailed("A new contract must start after the latest contract")
    # The new contract replaces the previous one from its start date.
    for previous in existing:
        if previous.end_date is None or previous.end_date >= data.start_date:
            previous.end_date = data.start_date - timedelta(days=1)

    contract = repo.add(db, Contract(employee_id=employee.id, contract_type=data.contract_type,
                                     start_date=data.start_date, end_date=data.end_date,
                                     salary=str(data.salary.quantize(Decimal("0.01")))))
    audit.record(db, "employee.contract_added", actor, "employee", employee.id,
                 f"{data.contract_type} from {data.start_date}")  # the salary is not logged
    db.commit()
    return _contract_out(contract, date.today())


# ---------- Qualifications ----------

def qualifications(db: Session, user, employee_id: int) -> list[Qualification]:
    employee = get_for(db, user, employee_id)
    return repo.qualifications(db, employee.id)


def add_qualification(db: Session, actor, employee_id: int, data: QualificationCreate) -> Qualification:
    employee = get(db, employee_id)
    item = repo.add(db, Qualification(employee_id=employee.id, **data.model_dump()))
    audit.record(db, "employee.qualification_added", actor, "employee", employee.id, f"{data.kind}: {data.title}")
    db.commit()
    return item


def delete_qualification(db: Session, actor, employee_id: int, qualification_id: int) -> None:
    item = repo.get_qualification(db, employee_id, qualification_id)
    if item is None:
        raise NotFound("Qualification not found")
    audit.record(db, "employee.qualification_deleted", actor, "employee", employee_id, item.title)
    repo.delete(db, item)
    db.commit()


# ---------- Documents ----------

def documents(db: Session, user, employee_id: int) -> list[EmployeeDocument]:
    employee = get(db, employee_id)
    _require_hr_or_self(user, employee)
    return repo.documents(db, employee.id)


def upload_document(db: Session, settings: Settings, actor, employee_id: int, title: str, category: str,
                    filename: str, content_type: str, content: bytes) -> EmployeeDocument:
    employee = get(db, employee_id)
    if content_type not in ALLOWED_DOCUMENT_TYPES:
        raise ValidationFailed("Upload a PDF, PNG, JPEG or Word document")
    if not content:
        raise ValidationFailed("The file is empty")
    if len(content) > settings.app.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"The file is larger than {settings.app.max_upload_mb} MB")

    # Files are stored under a random name, never under the name the user chose.
    key = uuid.uuid4().hex + ALLOWED_DOCUMENT_TYPES[content_type]
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    (settings.uploads_path / key).write_bytes(content)

    document = repo.add(db, EmployeeDocument(
        employee_id=employee.id, title=title, category=category, filename=filename[:255],
        content_type=content_type, size=len(content), storage_key=key, uploaded_by_id=actor.id,
    ))
    audit.record(db, "employee.document_uploaded", actor, "employee", employee.id, f"{category}: {title}")
    db.commit()
    return document


def document_file(db: Session, settings: Settings, user, employee_id: int, document_id: int):
    """The document and its path on disk; every download is audited (NFR-PRV-02)."""
    employee = get(db, employee_id)
    _require_hr_or_self(user, employee)
    document = repo.get_document(db, employee.id, document_id)
    if document is None:
        raise NotFound("Document not found")
    path = settings.uploads_path / document.storage_key
    if not path.is_file():
        raise NotFound("The file of this document is missing")
    audit.record(db, "employee.document_downloaded", user, "employee", employee.id, document.title)
    db.commit()
    return document, path


def delete_document(db: Session, settings: Settings, actor, employee_id: int, document_id: int) -> None:
    document = repo.get_document(db, employee_id, document_id)
    if document is None:
        raise NotFound("Document not found")
    audit.record(db, "employee.document_deleted", actor, "employee", employee_id, document.title)
    repo.delete(db, document)
    db.commit()
    (settings.uploads_path / document.storage_key).unlink(missing_ok=True)
