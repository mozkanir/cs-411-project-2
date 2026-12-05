"""Employee API (FR-CORE-01, FR-CORE-02, FR-CORE-03, FR-CORE-05).

- Only HR changes employee records.
- Reading is open to staff, but the service limits each person to the records they
  may see (NFR-PRV-04): HR and payroll see everyone; others see themselves and their
  direct reports.
"""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import Settings, get_app_settings
from app.core_hr.employees import service
from app.core_hr.employees.models import EmploymentStatus
from app.core_hr.employees.schemas import (
    ContractCreate,
    ContractOut,
    DocumentOut,
    EmployeeCreate,
    EmployeeCreated,
    EmployeeOut,
    EmployeeSummary,
    EmployeeUpdate,
    JobHistoryOut,
    PersonNode,
    QualificationCreate,
    QualificationOut,
    SelfUpdate,
    SensitiveData,
    Termination,
)
from app.database import get_db
from app.pagination import Page, PageParams, page_params
from app.platform.auth.dependencies import require_role
from app.platform.roles import INTERNAL_ROLES, Role

router = APIRouter(prefix="/api/employees", tags=["employees"])

staff = require_role(*INTERNAL_ROLES)
hr_only = require_role(Role.HR)

DocumentCategory = Literal["contract", "identity", "diploma", "certificate", "medical", "other"]
NOT_NULL_FIELDS = ("first_name", "last_name", "position_id")


# ---------- Employees ----------

@router.get("", response_model=Page[EmployeeSummary])
def list_employees(
    q: str | None = Query(None, max_length=100),
    department_id: int | None = None,
    status: EmploymentStatus | None = None,
    params: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    user=Depends(staff),
):
    items, total = service.search(db, user, params, q, department_id, status)
    return Page(items=items, total=total, page=params.page, size=params.size)


@router.post("", response_model=EmployeeCreated, status_code=201)
def create_employee(body: EmployeeCreate, db: Session = Depends(get_db), hr=Depends(hr_only),
                    settings: Settings = Depends(get_app_settings)):
    employee, password = service.create_employee(db, settings, hr, body)
    return EmployeeCreated(employee=service.to_out(db, employee), account_created=password is not None,
                           temporary_password=password)


@router.get("/me", response_model=EmployeeOut)
def my_record(db: Session = Depends(get_db), user=Depends(staff)):
    return service.to_out(db, service.get_own(db, user))


@router.patch("/me", response_model=EmployeeOut)
def update_my_record(body: SelfUpdate, db: Session = Depends(get_db), user=Depends(staff)):
    employee = service.update_own(db, user, body.model_dump(exclude_unset=True))
    return service.to_out(db, employee)


@router.get("/org-chart", response_model=list[PersonNode])
def people_chart(db: Session = Depends(get_db), _user=Depends(staff)):
    return service.people_chart(db)


@router.get("/{employee_id}", response_model=EmployeeOut)
def get_employee(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.to_out(db, service.get_for(db, user, employee_id))


@router.patch("/{employee_id}", response_model=EmployeeOut)
def update_employee(employee_id: int, body: EmployeeUpdate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    changes = body.model_dump(exclude_unset=True)
    for field in NOT_NULL_FIELDS:
        if changes.get(field, ...) is None:
            changes.pop(field)
    return service.to_out(db, service.update_employee(db, hr, employee_id, changes))


@router.post("/{employee_id}/terminate", response_model=EmployeeOut)
def terminate_employee(employee_id: int, body: Termination, db: Session = Depends(get_db), hr=Depends(hr_only)):
    employee = service.terminate(db, hr, employee_id, body.termination_date, body.reason)
    return service.to_out(db, employee)


@router.get("/{employee_id}/sensitive", response_model=SensitiveData)
def sensitive_data(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.sensitive_data(db, user, employee_id)


@router.get("/{employee_id}/history", response_model=list[JobHistoryOut])
def job_history(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.job_history(db, user, employee_id)


# ---------- Contracts ----------

@router.get("/{employee_id}/contracts", response_model=list[ContractOut])
def list_contracts(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.contracts(db, user, employee_id)


@router.post("/{employee_id}/contracts", response_model=ContractOut, status_code=201)
def add_contract(employee_id: int, body: ContractCreate, db: Session = Depends(get_db), hr=Depends(hr_only)):
    return service.add_contract(db, hr, employee_id, body)


# ---------- Qualifications ----------

@router.get("/{employee_id}/qualifications", response_model=list[QualificationOut])
def list_qualifications(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.qualifications(db, user, employee_id)


@router.post("/{employee_id}/qualifications", response_model=QualificationOut, status_code=201)
def add_qualification(employee_id: int, body: QualificationCreate, db: Session = Depends(get_db),
                      hr=Depends(hr_only)):
    return service.add_qualification(db, hr, employee_id, body)


@router.delete("/{employee_id}/qualifications/{qualification_id}", status_code=204)
def delete_qualification(employee_id: int, qualification_id: int, db: Session = Depends(get_db),
                         hr=Depends(hr_only)):
    service.delete_qualification(db, hr, employee_id, qualification_id)


# ---------- Documents ----------

@router.get("/{employee_id}/documents", response_model=list[DocumentOut])
def list_documents(employee_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    return service.documents(db, user, employee_id)


@router.post("/{employee_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    employee_id: int,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=2, max_length=200),
    category: DocumentCategory = Form("other"),
    db: Session = Depends(get_db),
    hr=Depends(hr_only),
    settings: Settings = Depends(get_app_settings),
):
    # Read one byte more than the limit, so an oversized file is detected without reading it all.
    content = await file.read(settings.app.max_upload_mb * 1024 * 1024 + 1)
    return service.upload_document(db, settings, hr, employee_id, title.strip(), category,
                                   file.filename or "document", file.content_type or "", content)


@router.get("/{employee_id}/documents/{document_id}")
def download_document(employee_id: int, document_id: int, db: Session = Depends(get_db), user=Depends(staff),
                      settings: Settings = Depends(get_app_settings)):
    document, path = service.document_file(db, settings, user, employee_id, document_id)
    return FileResponse(path, media_type=document.content_type, filename=document.filename)


@router.delete("/{employee_id}/documents/{document_id}", status_code=204)
def delete_document(employee_id: int, document_id: int, db: Session = Depends(get_db), hr=Depends(hr_only),
                    settings: Settings = Depends(get_app_settings)):
    service.delete_document(db, settings, hr, employee_id, document_id)
