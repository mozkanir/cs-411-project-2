from datetime import date

from pydantic import BaseModel

from app.core_hr.attendance.models import Arrangement
from app.core_hr.attendance.schemas import AttendanceDay
from app.core_hr.employees.schemas import EmployeeSummary


class TeamMember(BaseModel):
    employee: EmployeeSummary
    arrangement: Arrangement
    today: AttendanceDay | None
    on_leave: str | None  # the leave type when the person is on approved leave today
    pending_leave_requests: int


class Team(BaseModel):
    date: date
    manager_id: int
    members: list[TeamMember]
    present: int
    on_leave: int
    pending_leave_requests: int
