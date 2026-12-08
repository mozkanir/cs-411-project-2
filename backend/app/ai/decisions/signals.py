"""Collects existing signals for a memo (FR-AI-15, AD-32).

Nothing is scored here. Match scores, readiness, gaps, ratings and the order of the options come from the modules that
own them, through their service functions and with the signed-in user, so the checks of those modules apply. Where a
function has no check of its own (recruitment), the role is checked by ``service.create`` before this code runs.

What is deliberately left out: protected attributes (the services used here do not return them), pay, attrition risk,
and free text such as cover letters, scorecard comments and notes.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.ai.decisions.models import ContextType
from app.ai.decisions.schemas import Factor
from app.analytics.skills import service as skills
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.errors import PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.roles import Role
from app.talent.recruitment import service as recruitment

PERSON = "{person}"  # stands for the pseudonym in the title of an option
MAX_GAPS = 4         # gaps listed per option
MAX_MOVES = 3        # open roles a team memo looks at
BANDS = {"ready_now": "ready now", "ready_soon": "ready after some development", "develop": "needs development"}


@dataclass
class OptionDraft:
    kind: str
    title: str
    factors: list[Factor]
    ref_id: int | None = None
    employee_id: int | None = None
    person_key: int | None = None  # who {person} in the title is: an employee or, for recruitment, an application


@dataclass
class Memo:
    subject_title: str | None
    ranking: str
    options: list[OptionDraft]
    facts: list[Factor] = field(default_factory=list)
    employee_id: int | None = None  # the person the memo is about


def _rating(value: int | float) -> Factor:
    return Factor(label="Latest performance rating", value=f"{value:g} of 5",
                  effect="for" if value >= 4 else "against" if value <= 2 else "info")


def _readiness(percent: int, band: str) -> Factor:
    effect = {"ready_now": "for", "ready_soon": "info", "develop": "against"}[band]
    return Factor(label="Skill readiness", value=f"{percent} %, {BANDS[band]}", effect=effect)


def _gap(name: str, current: int, required: int) -> Factor:
    return Factor(label=f"Gap in {name}", value=f"level {current}, the role needs {required}", effect="against")


# ---------- Recruitment: the applicants of a posting ----------

def _applicant(db: Session, settings: Settings, application_id: int) -> OptionDraft:
    a = recruitment.application_detail(db, settings, application_id)
    factors = []
    if a.match_score is not None:
        factors.append(Factor(label="Skill match", value=f"{a.match_score:g} %",
                              effect="for" if a.match_score >= 80 else "against" if a.match_score < 50 else "info"))
    factors += [_gap(g.competency_name, g.current, g.required) for g in a.skill_match if g.gap > 0][:MAX_GAPS]
    ratings = [i.average_rating for i in a.interviews if i.average_rating is not None]
    factors += [Factor(label="Average interview rating", value=f"{r:g} of 5",
                       effect="for" if r >= 4 else "against" if r < 3 else "info") for r in ratings]
    votes = [str(c.recommendation) for i in a.interviews for c in i.scorecards if c.recommendation]
    if votes:
        yes = votes.count("hire")
        factors.append(Factor(label="Interviewers who recommend hiring", value=f"{yes} of {len(votes)}",
                              effect="for" if yes == len(votes) else "against" if not yes else "info"))
    else:
        factors.append(Factor(label="Interviews", value="no scorecard yet"))
    factors.append(Factor(label="Stage", value=a.stage))
    if a.internal:
        factors.append(Factor(label="Internal applicant", value="yes"))
    return OptionDraft("applicant", PERSON, factors, ref_id=a.id, employee_id=a.employee_id, person_key=a.id)


def _recruitment(db: Session, settings: Settings, user, posting_id: int) -> Memo:
    posting = recruitment.get_posting(db, posting_id)
    if any(a.posting_id == posting.id for a in recruitment.my_applications(db, user)):
        raise PermissionDenied("You applied for this job yourself, so a colleague has to handle it")
    items, total = recruitment.list_applications(db, PageParams(1, settings.ai.decisions.max_options), posting.id,
                                                 stage="active", sort="score")
    if not items:
        raise ValidationFailed("There are no open applications for this job")
    return Memo(
        posting.title, "Skill match of the application, calculated by recruitment. Interview results are shown but do "
                       "not change the order.",
        [_applicant(db, settings, a.id) for a in items],
        [Factor(label="Department", value=posting.department_name),
         Factor(label="Open seats", value=str(max(posting.seats - posting.filled, 0))),
         Factor(label="Open applications", value=str(total))])


# ---------- Internal mobility: people for a position ----------

def _match_factors(m) -> list[Factor]:
    factors = [_readiness(m.readiness, m.band), *[_gap(g.name, g.current, g.required) for g in m.gaps[:MAX_GAPS]]]
    if m.rating is not None:
        factors.append(_rating(m.rating))
    if m.potential:
        factors.append(Factor(label="Potential", value=str(m.potential), effect="for" if m.potential == "high" else "info"))
    if m.on_path:
        factors.append(Factor(label="Career path", value="the role is one of the next steps", effect="for"))
    if m.successor:
        factors.append(Factor(label="Succession plan", value=f"nominated, {m.successor}", effect="for"))
    if m.gaps and m.trainings:
        factors.append(Factor(label="Open trainings for the gaps", value=", ".join(m.trainings[:3]), effect="for"))
    return factors


def _mobility(db: Session, settings: Settings, user, position_id: int) -> Memo:
    found = skills.matches(db, settings, user, position_id)
    if not found.items:
        raise ValidationFailed("Nobody with assessed skills could move into this position")
    return Memo(
        found.role.title, "Matching of skills intelligence: readiness first, then missing levels, performance and "
                          "career path.",
        [OptionDraft("person", PERSON, _match_factors(m), ref_id=position_id, employee_id=m.employee_id,
                     person_key=m.employee_id) for m in found.items[:settings.ai.decisions.max_options]],
        [Factor(label="Department", value=found.role.department_name),
         Factor(label="Vacant seats", value=str(found.role.vacant)),
         Factor(label="Required skills", value=", ".join(f"{r.name} {r.level}" for r in found.requirements)),
         Factor(label="People compared", value=f"{found.total} ({found.scope_label})")])


# ---------- Development of a person ----------

def _training(t) -> OptionDraft:
    factors = [Factor(label="Closes", value=", ".join(t.closes), effect="for"),
               Factor(label="For", value="the current role" if t.for_role == "Current role" else f"the role {t.for_role}")]
    if t.seats_left is not None:
        factors.append(Factor(label="Seats left", value=str(t.seats_left), effect="info" if t.seats_left else "against"))
    if t.start_date:
        factors.append(Factor(label="Starts", value=f"{t.start_date:%d %b %Y}"))
    return OptionDraft("training", t.title, factors, ref_id=t.program_id)


def _role(r) -> OptionDraft:
    factors = [_readiness(r.readiness, r.band), *[_gap(g.name, g.current, g.required) for g in r.gaps[:MAX_GAPS]]]
    if r.on_path:
        factors.append(Factor(label="Career path", value="one of the next steps", effect="for"))
    factors.append(Factor(label="Vacant seats", value=str(r.vacant), effect="for" if r.vacant else "against"))
    return OptionDraft("role", f"Next role: {r.title}", factors, ref_id=r.position_id)


def _development(db: Session, settings: Settings, user, employee_id: int) -> Memo:
    p = skills.person(db, settings, user, employee_id)
    trainings = [_training(t) for t in p.trainings if t.status is None]
    next_roles = [_role(r) for r in p.roles if r.on_path or r.band != "develop"]
    most = settings.ai.decisions.max_options
    kept = trainings[:max(most - min(len(next_roles), 2), 1)]  # leaves room for two roles
    options = kept + next_roles[:most - len(kept)]
    if not options:
        raise ValidationFailed("There is no open training or role that would develop this person at the moment")
    facts = [_readiness(p.current.readiness, p.current.band),
             *[_gap(g.name, g.current, g.required) for g in p.current.gaps[:MAX_GAPS]]]
    if p.strengths:
        facts.append(Factor(label="Strengths", value=", ".join(f"{s.name} {s.level}" for s in p.strengths[:4]), effect="for"))
    if p.rating is not None:
        facts.append(_rating(p.rating))
    if p.potential:
        facts.append(Factor(label="Potential", value=str(p.potential)))
    booked = [t.title for t in p.trainings if t.status]
    if booked:
        facts.append(Factor(label="Already requested or approved", value=", ".join(booked)))
    return Memo(None, "Trainings for gaps in the current role, then for the next role, then roles by readiness, in the "
                      "order of skills intelligence.", options, facts, employee_id=p.employee_id)


# ---------- Allocation of a team ----------

def _open_positions(db: Session, settings: Settings, user, department_id: int | None) -> list[int]:
    if user.has_any_role(Role.HR):
        return [b.position_id for b in skills.roles(db, settings, user, department_id)
                if max(b.vacant, b.requisition_seats) and (b.ready_now or b.ready_soon)]
    departments = {e.department_id for e in employees.direct_reports(db, employees.get_own(db, user))}
    return [p.id for p in organization.list_positions(db) if p.vacant and p.department_id in departments]


def _moves(db: Session, settings: Settings, user, department_id: int | None) -> list[OptionDraft]:
    """The best match of skills intelligence for each open role; a person is proposed for one role only."""
    moves, used = [], set()
    for position_id in _open_positions(db, settings, user, department_id):
        try:
            found = skills.matches(db, settings, user, position_id)
        except ValidationFailed:  # a position without required skills
            continue
        best = next((m for m in found.items if m.band != "develop" and m.employee_id not in used), None)
        if best:
            used.add(best.employee_id)
            moves.append(OptionDraft("person", f"Move {PERSON} into {found.role.title}", _match_factors(best),
                                     ref_id=position_id, employee_id=best.employee_id, person_key=best.employee_id))
        if len(moves) == MAX_MOVES:
            break
    return moves


def _allocation(db: Session, settings: Settings, user, department_id: int | None) -> Memo:
    if user.has_any_role(Role.HR) and department_id is None:
        raise ValidationFailed("Choose a department")
    if not user.has_any_role(Role.HR) and department_id is not None:
        raise PermissionDenied("Managers get this memo for their own team")
    overview = skills.overview(db, settings, user, department_id)
    measures = [OptionDraft(r.kind, r.title, [Factor(label="Finding", value=r.text, effect="for")],
                            ref_id=r.program_id or r.competency_id)
                for r in overview.recommendations if r.kind != "internal"]  # moves are shown with people below
    options = (_moves(db, settings, user, department_id) + measures)[:settings.ai.decisions.max_options]
    if not options:
        raise ValidationFailed("Skills intelligence has no findings for this team at the moment")
    facts = [Factor(label="People", value=str(overview.scope.employees))]
    facts += [Factor(label=k.label, value=f"{k.value:g} {k.unit or ''}".strip()) for k in overview.kpis
              if k.key in ("readiness", "gap_people", "shortages") and k.value is not None]
    return Memo(overview.scope.label, "First the best internal match for each open role, then the measures of skills "
                                      "intelligence in its order.", options, facts)


GATHER: dict[ContextType, Callable[[Session, Settings, object, int | None], Memo]] = {
    ContextType.RECRUITMENT: _recruitment,
    ContextType.MOBILITY: _mobility,
    ContextType.DEVELOPMENT: _development,
    ContextType.ALLOCATION: _allocation,
}
