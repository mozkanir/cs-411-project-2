"""Manager self-service: one view of the direct reports (FR-CORE-15).

The view combines employees, attendance and leave through their services, so the
team page needs one request. Decisions use the leave API.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.config import Settings
from app.core_hr.attendance import service as attendance
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.team.schemas import Team, TeamMember


def my_team(db: Session, settings: Settings, user) -> Team:
    me = employees.get_own(db, user)
    reports = employees.direct_reports(db, me)
    ids = [e.id for e in reports]
    days = attendance.days_on(db, settings, ids, date.today())
    arrangements = attendance.arrangements_by_employee(db, ids)
    away = leave.on_leave_today(db, ids)
    pending = leave.pending_by_employee(db, ids)

    members = [TeamMember(employee=employees.to_summary(e), arrangement=arrangements[e.id], today=days.get(e.id),
                          on_leave=away.get(e.id), pending_leave_requests=pending.get(e.id, 0)) for e in reports]
    return Team(date=date.today(), manager_id=me.id, members=members, present=len(days), on_leave=len(away),
                pending_leave_requests=sum(pending.values()))
