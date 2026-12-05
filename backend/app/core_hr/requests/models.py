"""General HR requests from employees (FR-CORE-14)."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core_hr.employees.models import Employee
from app.database import Base


class RequestCategory(StrEnum):
    EMPLOYMENT_CERTIFICATE = "employment_certificate"
    SALARY_CERTIFICATE = "salary_certificate"
    DOCUMENT_UPDATE = "document_update"
    ATTENDANCE_CORRECTION = "attendance_correction"
    PERSONAL_DATA = "personal_data"
    OTHER = "other"


class RequestStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


OPEN_STATUSES = (RequestStatus.OPEN, RequestStatus.IN_PROGRESS)


class HRRequest(Base):
    __tablename__ = "hr_requests"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    category: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(150))
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default=RequestStatus.OPEN, index=True)
    response: Mapped[str | None] = mapped_column(Text)
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    handled_by_name: Mapped[str | None] = mapped_column(String(200))
    handled_at: Mapped[datetime | None]

    employee: Mapped[Employee] = relationship(lazy="selectin")
