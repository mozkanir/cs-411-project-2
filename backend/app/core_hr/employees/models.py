"""Employee records (FR-CORE-01, FR-CORE-02, FR-CORE-03, FR-CORE-05).

National ID, IBAN and salary are stored encrypted (NFR-PRV-01).
"""

from datetime import date
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core_hr.organization.models import Department, Position
from app.database import Base
from app.platform.privacy import EncryptedString


class EmploymentStatus(StrEnum):
    ACTIVE = "active"
    TERMINATED = "terminated"


class ContractType(StrEnum):
    PERMANENT = "permanent"
    FIXED_TERM = "fixed_term"
    PART_TIME = "part_time"
    INTERNSHIP = "internship"


class QualificationKind(StrEnum):
    EDUCATION = "education"
    CERTIFICATE = "certificate"


class Employee(Base):
    __tablename__ = "employees"

    # Every employee signs in with a user account; the link is one-to-one.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    employee_no: Mapped[str | None] = mapped_column(String(20), unique=True)

    first_name: Mapped[str] = mapped_column(String(80), index=True)
    last_name: Mapped[str] = mapped_column(String(80), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    birth_date: Mapped[date | None] = mapped_column(Date)
    national_id: Mapped[str | None] = mapped_column(EncryptedString(255))
    iban: Mapped[str | None] = mapped_column(EncryptedString(255))

    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), index=True)

    hire_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default=EmploymentStatus.ACTIVE, index=True)
    termination_date: Mapped[date | None] = mapped_column(Date)
    termination_reason: Mapped[str | None] = mapped_column(Text)

    department: Mapped[Department] = relationship(lazy="selectin")
    position: Mapped[Position] = relationship(lazy="selectin")
    manager: Mapped["Employee | None"] = relationship(remote_side="Employee.id", lazy="selectin")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def is_active(self) -> bool:
        return self.status == EmploymentStatus.ACTIVE


class Contract(Base):
    __tablename__ = "contracts"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    contract_type: Mapped[str] = mapped_column(String(20))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    salary: Mapped[str] = mapped_column(EncryptedString(255))  # monthly gross, stored as a decimal string


class JobHistory(Base):
    """One row per period in a department and position; the open row has no end date."""

    __tablename__ = "job_history"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(200))

    department: Mapped[Department] = relationship(lazy="selectin")
    position: Mapped[Position] = relationship(lazy="selectin")


class Qualification(Base):
    __tablename__ = "qualifications"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    institution: Mapped[str | None] = mapped_column(String(200))
    obtained_on: Mapped[date | None] = mapped_column(Date)
    expires_on: Mapped[date | None] = mapped_column(Date)


class EmployeeDocument(Base):
    """A personnel document. The file itself is stored on disk under a random name."""

    __tablename__ = "employee_documents"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    storage_key: Mapped[str] = mapped_column(String(64), unique=True)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
