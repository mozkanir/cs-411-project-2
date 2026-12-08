"""Decision support with human oversight (FR-AI-15…18, AD-32).

    collect signals → replace people by labels → explain → save the memo → a person decides → the decision is recorded

A decision changes no other data. It leads to the page where the existing action is done (move an application, suggest
a role, enroll), and that module checks and audits it as always.

Who sees a memo is decided in ``repository._visible`` for lists and single memos alike: HR all, recruiters recruitment,
managers their direct reports. Nobody sees a memo in which they appear. Attrition risk is read when a memo is shown,
for HR and the direct manager, never for recruitment, and is neither stored nor sent to a model (AD-21, NFR-PRV-09).
"""

import json
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.ai.decisions import explanation as texts
from app.ai.decisions import repository as repo
from app.ai.decisions.models import ContextType, Recommendation, RecommendationOption, RecommendationStatus
from app.ai.decisions.schemas import (
    ContextOut,
    DecisionIn,
    Explanation,
    Factor,
    NextStep,
    OptionOut,
    OversightReport,
    OversightRow,
    RecommendationDetail,
    RecommendationIn,
    RecommendationOut,
    Subject,
)
from app.ai.decisions.signals import GATHER, PERSON
from app.ai.llm.gateway import LLMGateway
from app.ai.llm.pseudonyms import Pseudonyms
from app.ai.names import person_name
from app.analytics.attrition import service as attrition
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.database import utcnow
from app.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.pagination import PageParams
from app.platform.audit import service as audit
from app.platform.roles import Role
from app.talent.competencies import service as competencies
from app.talent.recruitment import service as recruitment

ROLES = {
    ContextType.RECRUITMENT: (Role.HR, Role.RECRUITER),
    ContextType.MOBILITY: (Role.HR, Role.MANAGER),
    ContextType.DEVELOPMENT: (Role.HR, Role.MANAGER),
    ContextType.ALLOCATION: (Role.HR, Role.MANAGER),
}
LABELS = {ContextType.RECRUITMENT: "Recruitment", ContextType.MOBILITY: "Internal mobility",
          ContextType.DEVELOPMENT: "Employee development", ContextType.ALLOCATION: "Team allocation"}
QUESTIONS = {
    ContextType.RECRUITMENT: "Which applicant should be considered next for this job?",
    ContextType.MOBILITY: "Who inside the company could move into this position?",
    ContextType.DEVELOPMENT: "Which training or role would develop this person?",
    ContextType.ALLOCATION: "How could open roles and missing skills in this team be covered?",
}


# ---------- What can be asked ----------

def contexts(db: Session, user) -> list[ContextOut]:
    return [ContextOut(context=c, label=LABELS[c], question=QUESTIONS[c],
                       needs_subject=c != ContextType.ALLOCATION or user.has_any_role(Role.HR),
                       search_people=c == ContextType.DEVELOPMENT and user.has_any_role(Role.HR),
                       subjects=_subjects(db, user, c))
            for c, roles in ROLES.items() if user.has_any_role(*roles)]


def _subjects(db: Session, user, context: ContextType) -> list[Subject]:
    hr = user.has_any_role(Role.HR)
    if context == ContextType.RECRUITMENT:
        postings, _total = recruitment.list_postings(db, PageParams(1, 100), "published")
        return [Subject(id=p.id, label=f"{p.title} · {p.department_name}") for p in postings]
    if context == ContextType.MOBILITY:
        with_skills = competencies.all_required_levels(db)
        positions = sorted((p for p in organization.list_positions(db) if p.id in with_skills),
                           key=lambda p: (not p.vacant, p.title))
        return [Subject(id=p.id, label=f"{p.title} · {p.department_name} ({p.vacant} vacant)") for p in positions]
    if context == ContextType.DEVELOPMENT:
        me = None if hr else employees.viewer_record(db, user)
        reports = employees.direct_reports(db, me) if me else []
        return [Subject(id=e.id, label=e.full_name) for e in reports if e.hire_date <= date.today()]  # started already
    return [Subject(id=d.id, label=d.name) for d in organization.list_departments(db)] if hr else []


# ---------- Names and labels ----------

def _people(db: Session, items: list[Recommendation], subject_only=False) -> dict:
    """{employee id: PersonRef} of everyone in the memos."""
    ids = {r.employee_id for r in items if r.employee_id}
    if not subject_only:
        ids |= {o.employee_id for r in items for o in r.options if o.employee_id}
    return employees.directory(db, ids)


def _pseudonyms(employee_id: int | None, people: list[tuple[int, str]], subject_name: str = "") -> Pseudonyms:
    """Labels in a fixed order: the subject, then the options by rank. Creating and showing a memo use the same order,
    so no list of labels and names has to be stored."""
    labels = Pseudonyms()
    if employee_id:
        labels.add(employee_id, subject_name)
    for key, name in people:
        labels.add(key, name)
    return labels


# ---------- Creating a memo (FR-AI-15, FR-AI-16) ----------

def create(db: Session, settings: Settings, llm: LLMGateway, user, data: RecommendationIn) -> RecommendationDetail:
    context = data.context
    if not user.has_any_role(*ROLES[context]):
        raise PermissionDenied("This kind of recommendation is not available for your role")
    if data.subject_id is None and context != ContextType.ALLOCATION:
        raise ValidationFailed("Choose what the recommendation is about")
    memo = GATHER[context](db, settings, user, data.subject_id)

    labels = _pseudonyms(memo.employee_id, [(o.person_key, "") for o in memo.options if o.person_key])
    titles = [o.title.replace(PERSON, labels.add(o.person_key, "")) if o.person_key else o.title for o in memo.options]
    subject = labels.add(memo.employee_id, "") if memo.employee_id else memo.subject_title
    given = texts.build_input(QUESTIONS[context], subject, memo.ranking, memo.facts,
                              [(title, o.factors) for title, o in zip(titles, memo.options, strict=True)])
    db.commit()  # gives the database connection back while the model writes
    written, offline = texts.explain(db, llm, user, given)

    # A newer memo about the same question replaces the user's undecided one; decided memos stay.
    repo.delete_pending(db, user.id, context, data.subject_id)
    recommendation = repo.add(db, Recommendation(
        context=context, subject_id=data.subject_id, subject_title=memo.subject_title, employee_id=memo.employee_id,
        facts=_dump(memo.facts), ranking=memo.ranking, explanation=written.model_dump_json(), offline=offline,
        status=RecommendationStatus.PENDING, created_by_id=user.id, created_by_name=person_name(db, user),
        options=[RecommendationOption(rank=rank, kind=o.kind, ref_id=o.ref_id, employee_id=o.employee_id, title=title,
                                      factors=_dump(o.factors))
                 for rank, (title, o) in enumerate(zip(titles, memo.options, strict=True), start=1)]))
    audit.record(db, "recommendation.created", user, "recommendation", recommendation.id,
                 f"{context}, {len(titles)} options")
    db.commit()
    return _detail(db, settings, user, recommendation)


def _dump(factors: list[Factor]) -> str:
    return json.dumps([f.model_dump() for f in factors], ensure_ascii=False)


def _load(text: str) -> list[Factor]:
    return [Factor(**f) for f in json.loads(text)]


# ---------- Reading ----------

def _viewer(db: Session, user) -> repo.Viewer:
    me = employees.viewer_record(db, user)
    reports = None
    if user.has_any_role(Role.MANAGER):
        reports = frozenset(e.id for e in employees.direct_reports(db, me)) if me else frozenset()
    return repo.Viewer(user.id, me.id if me else None, user.has_any_role(Role.HR), user.has_any_role(Role.RECRUITER),
                       reports)


def _get(db: Session, user, recommendation_id: int) -> Recommendation:
    recommendation = repo.get(db, _viewer(db, user), recommendation_id)
    if recommendation is None:
        raise NotFound("Recommendation not found")
    return recommendation


def _summary(r: Recommendation, people: dict) -> dict:
    title = r.subject_title
    if r.employee_id:
        title = people[r.employee_id].full_name if r.employee_id in people else "Former employee"
    return dict(id=r.id, context=r.context, context_label=LABELS[ContextType(r.context)], title=title, status=r.status,
                created_by_name=r.created_by_name, created_at=r.created_at, decided_by_name=r.decided_by_name,
                decided_at=r.decided_at)


def search(db: Session, user, params: PageParams, context: str | None, status: str | None):
    items, total = repo.search(db, _viewer(db, user), params, context, status)
    people = _people(db, items, subject_only=True)
    return [RecommendationOut(**_summary(r, people)) for r in items], total


def detail(db: Session, settings: Settings, user, recommendation_id: int) -> RecommendationDetail:
    recommendation = _get(db, user, recommendation_id)
    audit.record(db, "recommendation.viewed", user, "recommendation", recommendation.id, recommendation.context)
    db.commit()
    return _detail(db, settings, user, recommendation)


def _risks(db: Session, user, r: Recommendation, people: dict) -> dict[int, str]:
    """Attrition levels of today for the people this viewer may see them of (AD-21)."""
    if r.context == ContextType.RECRUITMENT or not people:
        return {}
    levels = attrition.current_levels(db) or {}
    me = employees.viewer_record(db, user)
    hr = user.has_any_role(Role.HR)
    return {i: levels[i] for i, person in people.items()
            if i in levels and person.user_id != user.id and (hr or (me is not None and person.manager_id == me.id))}


def _detail(db: Session, settings: Settings, user, r: Recommendation) -> RecommendationDetail:
    applicants = r.context == ContextType.RECRUITMENT
    people = {} if applicants else _people(db, [r])  # recruiters see the application, not the employee record
    named = []  # in the order of ``create``
    for o in r.options:
        if applicants:
            named.append((o.ref_id, recruitment.application_detail(db, settings, o.ref_id).full_name))
        elif o.employee_id:
            named.append((o.employee_id, people[o.employee_id].full_name))
    summary = _summary(r, people)
    show = _pseudonyms(r.employee_id, named, summary["title"]).decode
    written = Explanation.model_validate_json(r.explanation)
    points = {p.option: p.text for p in written.points}
    risks = _risks(db, user, r, people)
    return RecommendationDetail(
        **summary, facts=_load(r.facts), risk=risks.get(r.employee_id), ranking=r.ranking, summary=show(written.summary),
        offline=r.offline, chosen_rank=r.chosen_rank, reason=r.reason, next_step=_next_step(r),
        options=[OptionOut(rank=o.rank, kind=o.kind, title=show(o.title), factors=_load(o.factors),
                           detail=f"{people[o.employee_id].position_title} · {people[o.employee_id].department_name}"
                           if o.employee_id in people else None,
                           explanation=show(points.get(o.rank, "")), risk=risks.get(o.employee_id)) for o in r.options])


# ---------- Deciding (FR-AI-17) ----------

def decide(db: Session, settings: Settings, user, recommendation_id: int, data: DecisionIn) -> RecommendationDetail:
    r = _get(db, user, recommendation_id)
    if data.decision != "accepted" and not data.reason:
        raise ValidationFailed("Please give a reason when you do not follow the recommendation")
    chosen = None
    if data.decision == "accepted":
        if data.option not in (None, 1):
            raise ValidationFailed("Accepting means the first option; choose another one by overriding")
        chosen = 1
    elif data.decision == "overridden" and data.option is not None:
        if data.option == 1:
            raise ValidationFailed("The first option is the recommendation: accept it instead")
        if data.option not in {o.rank for o in r.options}:
            raise ValidationFailed("This option is not in the memo")
        chosen = data.option
    elif data.option is not None:
        raise ValidationFailed("A rejected recommendation has no chosen option")
    if not repo.decide(db, r.id, status=data.decision, chosen_rank=chosen, reason=data.reason, decided_by_id=user.id,
                       decided_by_name=person_name(db, user), decided_at=utcnow()):
        raise Conflict("This recommendation has already been decided")
    audit.record(db, f"recommendation.{data.decision}", user, "recommendation", r.id,
                 f"{r.context}, option {chosen}" if chosen else r.context)
    db.commit()
    return _detail(db, settings, user, _get(db, user, recommendation_id))


def _next_step(r: Recommendation) -> NextStep | None:
    """The existing page on which the chosen option is carried out."""
    o = next((o for o in r.options if o.rank == r.chosen_rank), None)
    if o is None:
        return None
    matching = "/skills-intelligence.html?tab=roles"
    if o.kind == "applicant":
        return NextStep(label="Open the application", href=f"/application.html?id={o.ref_id}")
    if o.kind == "person":
        return NextStep(label="Suggest the role", href=f"{matching}&position={o.ref_id}&person={o.employee_id}")
    if o.kind == "role":
        return NextStep(label="Suggest the role", href=f"{matching}&position={o.ref_id}&person={r.employee_id}")
    if o.kind == "training" and r.employee_id:
        return NextStep(label="Open skills and trainings", href=f"/skills.html?employee={r.employee_id}")
    if o.kind in ("training", "new_program"):
        return NextStep(label="Open learning", href="/learning.html")
    if o.kind == "hire":
        return NextStep(label="Open recruitment", href="/recruitment.html")
    if o.kind == "assess":
        return NextStep(label="Assess skills", href="/skills.html")
    return NextStep(label="Open skills intelligence", href="/skills-intelligence.html?tab=development")


# ---------- Oversight (FR-AI-18) ----------

def _row(context: ContextType | None, label: str, facts: list) -> OversightRow:
    count = {s: sum(1 for f in facts if f.status == s) for s in RecommendationStatus}
    decided = [f for f in facts if f.decided_at]
    days = [(f.decided_at - f.created_at).total_seconds() / 86400 for f in decided]
    return OversightRow(context=context, label=label, total=len(facts), **{str(s): n for s, n in count.items()},
                        acceptance_rate=round(100 * count["accepted"] / len(decided), 1) if decided else None,
                        average_days=round(sum(days) / len(days), 1) if days else None)


def oversight(db: Session, months: int) -> OversightReport:
    """How often people follow the recommendations. Counts only: no people, subjects or reasons."""
    facts = repo.facts_since(db, utcnow() - timedelta(days=round(30.44 * months)))
    return OversightReport(months=months, rows=[_row(c, LABELS[c], [f for f in facts if f.context == c])
                                                for c in ContextType],
                           total=_row(None, "All", facts), written_by_model=sum(1 for f in facts if not f.offline))


def delete_expired(db: Session, settings: Settings) -> int:
    """Memos are deleted after the retention period; runs when the application starts."""
    deleted = repo.delete_before(db, utcnow() - timedelta(days=settings.ai.decisions.history_days))
    db.commit()
    return deleted
