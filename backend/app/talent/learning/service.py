"""Learning & development (FR-TAL-14, FR-TAL-15).

- HR manages training programs: the competencies they develop (with the level reached),
  capacity, dates and an optional certificate.
- Employees enroll; their direct manager approves or rejects (HR when there is no manager).
  A program with a capacity cannot approve more people than its seats.
- HR marks an approved enrollment as completed. In one transaction the employee's
  competency levels are raised to the program's levels and, if the program gives a
  certificate, the certificate is added to the employee's qualifications through the
  Core HR service (no duplicated data).
- Skill gaps compare an employee's levels with their current or a target position;
  recommendations rank open programs by how many gap levels they close (rule-based,
  explainable; Module 4 can add AI on top).

Events: ``enrollment.requested`` (the approver is notified), ``enrollment.decided``.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.core_hr.employees import service as employees
from app.core_hr.employees.schemas import QualificationCreate
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.platform.audit import service as audit
from app.platform.events import bus
from app.platform.roles import Role
from app.platform.users import service as users
from app.talent.competencies import service as competencies
from app.talent.learning import repository as repo
from app.talent.learning.models import (
    ACTIVE_ENROLLMENT,
    Enrollment,
    EnrollmentStatus,
    ProgramStatus,
    TrainingCompetency,
    TrainingProgram,
)
from app.talent.learning.schemas import (
    EnrollmentOut,
    GapReport,
    ProgramCompetencyOut,
    ProgramFact,
    ProgramIn,
    ProgramOut,
    Recommendation,
)


# ---------- Programs ----------

def _program_out(db: Session, program: TrainingProgram, catalog=None, my_status=None) -> ProgramOut:
    catalog = catalog or competencies.names(db)
    return ProgramOut(
        id=program.id, title=program.title, description=program.description, provider=program.provider,
        delivery=program.delivery, start_date=program.start_date, duration_hours=program.duration_hours,
        capacity=program.capacity, seats_taken=repo.seats_taken(db, program.id),
        certificate_name=program.certificate_name, status=program.status,
        competencies=[ProgramCompetencyOut(competency_id=c.competency_id, competency_name=catalog[c.competency_id].name,
                                           level_gained=c.level_gained) for c in program.competencies],
        my_status=my_status)


def _get_program(db: Session, program_id: int) -> TrainingProgram:
    program = repo.get_program(db, program_id)
    if program is None:
        raise NotFound("Training program not found")
    return program


def list_programs(db: Session, user, status: str | None = None) -> list[ProgramOut]:
    me = employees.viewer_record(db, user)
    mine = {e.program_id: e.status for e in repo.enrollments(db, employee_ids=[me.id])} if me else {}
    catalog = competencies.names(db)
    return [_program_out(db, p, catalog, mine.get(p.id)) for p in repo.programs(db, status)]


def _apply(db: Session, program: TrainingProgram, data: ProgramIn) -> None:
    catalog = competencies.names(db)
    unknown = [c.competency_id for c in data.competencies if c.competency_id not in catalog]
    if unknown:
        raise NotFound(f"Unknown competency id(s): {', '.join(map(str, unknown))}")
    for field in ("title", "description", "provider", "delivery", "start_date", "duration_hours", "capacity",
                  "certificate_name", "status"):
        setattr(program, field, getattr(data, field))
    program.competencies = [TrainingCompetency(competency_id=c.competency_id, level_gained=c.level_gained)
                            for c in data.competencies]


def create_program(db: Session, actor, data: ProgramIn) -> ProgramOut:
    program = TrainingProgram()
    _apply(db, program, data)
    repo.add(db, program)
    audit.record(db, "training.created", actor, "training_program", program.id, program.title)
    db.commit()
    return _program_out(db, program)


def update_program(db: Session, actor, program_id: int, data: ProgramIn) -> ProgramOut:
    program = _get_program(db, program_id)
    if data.capacity is not None and data.capacity < repo.seats_taken(db, program.id):
        raise Conflict("The capacity cannot be lower than the number of approved participants")
    _apply(db, program, data)
    audit.record(db, "training.updated", actor, "training_program", program.id, program.title)
    db.commit()
    db.refresh(program)
    return _program_out(db, program)


# ---------- Enrollments ----------

def _approver(db: Session, employee):
    """The direct manager decides; without one, HR does."""
    return employees.get(db, employee.manager_id) if employee.manager_id else None


def _can_decide(db: Session, user, enrollment: Enrollment) -> bool:
    if enrollment.status != EnrollmentStatus.REQUESTED:
        return False
    employee = employees.get(db, enrollment.employee_id)
    if employee.user_id == user.id:
        return False
    manager = _approver(db, employee)
    return (manager is not None and manager.user_id == user.id) or user.has_any_role(Role.HR)


def _enrollment_out(db: Session, user, enrollment: Enrollment) -> EnrollmentOut:
    own = employees.get(db, enrollment.employee_id).user_id == user.id
    return EnrollmentOut(
        id=enrollment.id, program_id=enrollment.program_id, program_title=enrollment.program.title,
        employee_id=enrollment.employee_id, employee_name=enrollment.employee_name, status=enrollment.status,
        note=enrollment.note, decided_by_name=enrollment.decided_by_name, decided_at=enrollment.decided_at,
        completed_at=enrollment.completed_at, created_at=enrollment.created_at,
        can_decide=_can_decide(db, user, enrollment),
        can_complete=user.has_any_role(Role.HR) and enrollment.status == EnrollmentStatus.APPROVED,
        can_cancel=own and enrollment.status in (EnrollmentStatus.REQUESTED, EnrollmentStatus.APPROVED))


def enroll(db: Session, user, program_id: int, note: str | None) -> EnrollmentOut:
    me = employees.get_own(db, user)
    if not me.is_active:
        raise PermissionDenied("Former employees cannot enroll")
    program = _get_program(db, program_id)
    if program.status != ProgramStatus.OPEN:
        raise Conflict("This training is not open for enrollment")
    if repo.active_enrollment(db, program.id, me.id):
        raise Conflict("You are already enrolled in this training")
    enrollment = repo.add(db, Enrollment(program_id=program.id, employee_id=me.id, employee_name=me.full_name,
                                         note=note))
    manager = _approver(db, me)
    approvers = [manager.user_id] if manager else users.active_ids_with_role(db, "hr")
    audit.record(db, "training.enrollment_requested", user, "employee", me.id, program.title)
    bus.publish("enrollment.requested", db=db, actor=user, enrollment_id=enrollment.id, program_title=program.title,
                employee_name=me.full_name, approver_user_ids=approvers,
                manager_user_id=manager.user_id if manager else None)
    db.commit()
    db.refresh(enrollment)
    return _enrollment_out(db, user, enrollment)


def _get_enrollment(db: Session, enrollment_id: int) -> Enrollment:
    enrollment = repo.get_enrollment(db, enrollment_id)
    if enrollment is None:
        raise NotFound("Enrollment not found")
    return enrollment


def decide(db: Session, user, enrollment_id: int, approved: bool, note: str | None) -> EnrollmentOut:
    enrollment = _get_enrollment(db, enrollment_id)
    if enrollment.status != EnrollmentStatus.REQUESTED:
        raise Conflict("This enrollment has already been decided")
    if not _can_decide(db, user, enrollment):
        raise PermissionDenied("Only the employee's manager or HR can decide")
    program = enrollment.program
    if approved and program.capacity is not None and repo.seats_taken(db, program.id) >= program.capacity:
        raise Conflict("This training is full")
    enrollment.status = EnrollmentStatus.APPROVED if approved else EnrollmentStatus.REJECTED
    enrollment.decided_by_name, enrollment.decided_at = user.full_name, utcnow()
    if note:
        enrollment.note = note
    employee = employees.get(db, enrollment.employee_id)
    audit.record(db, f"training.enrollment_{enrollment.status}", user, "employee", employee.id, program.title)
    bus.publish("enrollment.decided", db=db, actor=user, enrollment_id=enrollment.id, program_title=program.title,
                approved=approved, user_id=employee.user_id)
    db.commit()
    return _enrollment_out(db, user, enrollment)


def complete(db: Session, actor, enrollment_id: int) -> EnrollmentOut:
    """Mark an approved enrollment as completed; levels and certificate in the same transaction."""
    enrollment = _get_enrollment(db, enrollment_id)
    if enrollment.status != EnrollmentStatus.APPROVED:
        raise Conflict("Only an approved enrollment can be completed")
    program = enrollment.program
    enrollment.status, enrollment.completed_at = EnrollmentStatus.COMPLETED, utcnow()
    for item in program.competencies:
        competencies.raise_level(db, enrollment.employee_id, item.competency_id, item.level_gained, actor)
    audit.record(db, "training.completed", actor, "employee", enrollment.employee_id, program.title)
    if program.certificate_name:
        qualification = QualificationCreate(kind="certificate", title=program.certificate_name,
                                            institution=program.provider, obtained_on=date.today())
        employees.add_qualification(db, actor, enrollment.employee_id, qualification)  # commits everything
    else:
        db.commit()
    return _enrollment_out(db, actor, enrollment)


def cancel(db: Session, user, enrollment_id: int) -> EnrollmentOut:
    enrollment = _get_enrollment(db, enrollment_id)
    if employees.get(db, enrollment.employee_id).user_id != user.id:
        raise PermissionDenied("You can only cancel your own enrollments")
    if enrollment.status not in (EnrollmentStatus.REQUESTED, EnrollmentStatus.APPROVED):
        raise Conflict("This enrollment cannot be cancelled")
    enrollment.status = EnrollmentStatus.CANCELLED
    db.commit()
    return _enrollment_out(db, user, enrollment)


def list_enrollments(db: Session, user, scope: str = "mine", program_id: int | None = None,
                     status: str | None = None) -> list[EnrollmentOut]:
    """``mine``; ``approvals``: requests the user can decide; ``all``: HR."""
    if scope == "all":
        if not user.has_any_role(Role.HR):
            raise PermissionDenied("Only HR can see every enrollment")
        items = repo.enrollments(db, program_id, status=status)
    elif scope == "approvals":
        if user.has_any_role(Role.HR):
            items = repo.enrollments(db, program_id, status=EnrollmentStatus.REQUESTED)
        else:
            me = employees.viewer_record(db, user)
            reports = [e.id for e in employees.direct_reports(db, me)] if me else []
            items = repo.enrollments(db, program_id, reports, EnrollmentStatus.REQUESTED)
        items = [e for e in items if _can_decide(db, user, e)]
    else:
        me = employees.viewer_record(db, user)
        items = repo.enrollments(db, program_id, [me.id], status) if me else []
    return [_enrollment_out(db, user, e) for e in items]


def training_history(db: Session, employee_id: int | None = None) -> list[dict]:
    """Completed trainings, for Module 3."""
    items = repo.enrollments(db, employee_ids=[employee_id] if employee_id else None,
                             status=EnrollmentStatus.COMPLETED)
    return [{"employee_id": e.employee_id, "program_id": e.program_id, "program_title": e.program.title,
             "completed_at": e.completed_at} for e in items]


def program_facts(db: Session) -> list[ProgramFact]:
    """Open programs with the levels they develop, their seats and their requested and approved
    participants, in a few queries (Module 3: skills intelligence)."""
    programs = repo.programs(db, ProgramStatus.OPEN)
    waiting: dict[int, dict[str, list[int]]] = {p.id: {"requested": [], "approved": []} for p in programs}
    for e in repo.open_enrollments(db, list(waiting)):
        waiting[e.program_id][e.status].append(e.employee_id)
    return [ProgramFact(program_id=p.id, title=p.title, start_date=p.start_date, capacity=p.capacity,
                        seats_taken=repo.seats_taken(db, p.id),
                        levels={c.competency_id: c.level_gained for c in p.competencies},
                        requested=waiting[p.id]["requested"], approved=waiting[p.id]["approved"])
            for p in programs]


# ---------- Skill gaps and recommendations (FR-TAL-15) ----------

def recommend_trainings(db: Session, employee_id: int, position_id: int | None = None,
                        required: dict[int, int] | None = None) -> list[Recommendation]:
    """Open programs ranked by how many gap levels they close."""
    employee = employees.get(db, employee_id)
    required = required if required is not None else competencies.required_levels(db, position_id or employee.position_id)
    current = competencies.employee_levels(db, employee.id)
    taken = {e.program_id for e in repo.enrollments(db, employee_ids=[employee.id]) if e.status in ACTIVE_ENROLLMENT}
    catalog = competencies.names(db)
    result = []
    for program in repo.programs(db, ProgramStatus.OPEN):
        if program.id in taken:
            continue
        score, closes = 0, []
        for item in program.competencies:
            need, have = required.get(item.competency_id, 0), current.get(item.competency_id, 0)
            gain = min(item.level_gained, need) - have
            if gain > 0:
                score += gain
                closes.append(f"{catalog[item.competency_id].name} {have} → {min(item.level_gained, need)}")
        if score:
            result.append(Recommendation(program=_program_out(db, program, catalog), closes=closes, score=score))
    return sorted(result, key=lambda r: (-r.score, r.program.title))


def gap_report(db: Session, user, employee_id: int | None, position_id: int | None) -> GapReport:
    employee = employees.get_for(db, user, employee_id) if employee_id else employees.get_own(db, user)
    position = organization.get_position(db, position_id or employee.position_id)
    required = competencies.required_levels(db, position.id)
    current = competencies.employee_levels(db, employee.id)
    return GapReport(
        employee_id=employee.id, employee_name=employee.full_name, position_id=position.id,
        position_title=position.title, is_current_position=position.id == employee.position_id,
        readiness=competencies.readiness(required, current),
        gaps=[g for g in competencies.gaps(required, current, competencies.names(db)) if g.gap > 0],
        recommendations=recommend_trainings(db, employee.id, required=required))
