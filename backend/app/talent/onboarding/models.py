"""Onboarding & offboarding checklists (FR-TAL-07, FR-TAL-08, AD-10)."""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ChecklistKind(StrEnum):
    ONBOARDING = "onboarding"
    OFFBOARDING = "offboarding"


class Responsible(StrEnum):
    HR = "hr"
    IT = "it"
    MANAGER = "manager"
    EMPLOYEE = "employee"


class ChecklistTemplate(Base):
    __tablename__ = "checklist_templates"

    kind: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(120))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))  # None: the default template
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    tasks: Mapped[list["TemplateTask"]] = relationship(back_populates="template", lazy="selectin",
                                                       cascade="all, delete-orphan", order_by="TemplateTask.position")


class TemplateTask(Base):
    __tablename__ = "template_tasks"

    template_id: Mapped[int] = mapped_column(ForeignKey("checklist_templates.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    responsible: Mapped[str] = mapped_column(String(20))
    due_offset_days: Mapped[int] = mapped_column(Integer, default=0)  # relative to the hire / termination date
    position: Mapped[int] = mapped_column(Integer, default=0)

    template: Mapped[ChecklistTemplate] = relationship(back_populates="tasks")


class Checklist(Base):
    __tablename__ = "checklists"

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    employee_name: Mapped[str] = mapped_column(String(200))
    department_name: Mapped[str | None] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(20), index=True)
    template_name: Mapped[str] = mapped_column(String(120))
    start_date: Mapped[date] = mapped_column(Date)  # hire date or termination date
    completed_at: Mapped[datetime | None]

    tasks: Mapped[list["ChecklistTask"]] = relationship(back_populates="checklist", lazy="selectin",
                                                        cascade="all, delete-orphan",
                                                        order_by="ChecklistTask.due_date")


class ChecklistTask(Base):
    __tablename__ = "checklist_tasks"

    checklist_id: Mapped[int] = mapped_column(ForeignKey("checklists.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    responsible: Mapped[str] = mapped_column(String(20), index=True)
    assignee_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # None: the HR / IT pool
    due_date: Mapped[date] = mapped_column(Date, index=True)
    completed_at: Mapped[datetime | None]
    completed_by_name: Mapped[str | None] = mapped_column(String(200))

    checklist: Mapped[Checklist] = relationship(back_populates="tasks", lazy="selectin")
