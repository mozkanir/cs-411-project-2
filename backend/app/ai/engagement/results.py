"""Survey results: aggregates of groups with at least k responses, after the survey has ended (FR-AI-23, NFR-PRV-14).

While a survey runs there are no results at all: watching them change after each response would show single answers.
HR and executives see the company and its departments. Managers see the groups that consist only of people who report
to them, directly or indirectly; nothing about managers is stored with the responses.
"""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.ai.engagement import groups as gr
from app.ai.engagement import repository as repo
from app.ai.engagement.models import Survey
from app.ai.engagement.schemas import (
    DepartmentEngagement,
    GroupResult,
    QuestionResult,
    SurveyResults,
    TopicCount,
    TrendPoint,
)
from app.core_hr.employees import service as employees
from app.core_hr.organization import service as organization
from app.errors import PermissionDenied
from app.platform.roles import Role

SEE_ALL = (Role.HR, Role.EXECUTIVE)


def is_closed(survey: Survey) -> bool:
    return survey.published_at is not None and (survey.closed_at is not None or survey.ends_on < date.today())


def ended_on(survey: Survey) -> date:
    return min(survey.closed_at.astimezone().date(), survey.ends_on) if survey.closed_at else survey.ends_on


def group_map(survey: Survey) -> dict[int, int | None]:
    return {int(d): g for d, g in json.loads(survey.groups).items()}


def invited(survey: Survey) -> dict[int | None, int]:
    return {int(g) if g else None: n for g, n in json.loads(survey.invited).items()}


def active_people(db: Session) -> list:
    today = date.today()
    return [r for r in employees.workforce(db, today, today)
            if r.hire_date <= today and (r.termination_date is None or r.termination_date > today)]


# ---------- Scope ----------

@dataclass
class Scope:
    label: str
    departments: set[int] | None  # departments whose people all report to the manager; None: the whole company


def scope_of(db: Session, user) -> Scope:
    if user.has_any_role(*SEE_ALL):
        return Scope("Whole company", None)
    me = employees.viewer_record(db, user)
    if me is None or not user.has_any_role(Role.MANAGER):
        raise PermissionDenied("Survey results are for HR, executives and managers")
    people = active_people(db)
    reports = defaultdict(list)
    for p in people:
        reports[p.manager_id].append(p.id)
    team, stack = {me.id}, [me.id]
    while stack:
        for employee_id in reports[stack.pop()]:
            if employee_id not in team:
                team.add(employee_id)
                stack.append(employee_id)
    outside = {p.department_id for p in people if p.id not in team}
    return Scope("Your organization", {p.department_id for p in people if p.id in team} - outside)


def _groups_in(survey: Survey, scope: Scope, used: set[int]) -> set[int | None]:
    """The groups of a survey that lie completely in the scope. ``used`` are the departments with people today."""
    members = defaultdict(set)
    for department_id, group in group_map(survey).items():
        members[group].add(department_id)
    if scope.departments is None:
        return set(members)
    return {g for g, ds in members.items() if g is not None and ds & used and ds & used <= scope.departments}


# ---------- Figures ----------

def _average(counts: Counter) -> float | None:
    n = sum(counts.values())
    return sum(v * c for v, c in counts.items()) / n if n else None


def _percent(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _figures(survey: Survey, tally: repo.Tally, people: int | None) -> dict:
    likert, enps = Counter(), Counter()
    for q in survey.questions:
        if q.kind == "likert":
            likert += tally.values[q.id]
        elif q.kind == "enps":
            enps += tally.values[q.id]
    average, voters = _average(likert), sum(enps.values())
    net = sum(n for v, n in enps.items() if v >= 9) - sum(n for v, n in enps.items() if v <= 6)
    return dict(responses=tally.responses, invited=people,
                participation=min(_percent(tally.responses, people), 100.0) if people else None,
                score=round((average - 1) * 25, 1) if average is not None else None,
                enps=round(100 * net / voters) if voters else None)


def _moods(tally: repo.Tally, shown: bool) -> dict:
    total = sum(tally.sentiments.values())
    return {m: _percent(tally.sentiments[m], total) if shown else None for m in ("positive", "neutral", "negative")}


def _questions(survey: Survey, tally: repo.Tally, distribution: bool) -> list[QuestionResult]:
    out = []
    for q in survey.questions:
        if q.kind != "text":
            average, counts = _average(tally.values[q.id]), tally.values[q.id]
            out.append(QuestionResult(
                question_id=q.id, kind=q.kind, text=q.text, average=round(average, 2) if average is not None else None,
                distribution={v: counts[v] for v in (range(1, 6) if q.kind == "likert" else range(11))}
                if distribution else None))
    return out


def _hidden(department_id: int | None, name: str, people: int | None) -> GroupResult:
    return GroupResult(department_id=department_id, name=name, invited=people, responses=None, participation=None,
                       score=None, enps=None, positive=None, neutral=None, negative=None, topics=[], questions=[],
                       suppressed=True)


@dataclass
class _Tallied:
    groups: dict[int, repo.Tally]  # the groups in the scope
    total: repo.Tally
    people: dict[int | None, int]  # invited people of these groups
    shown: set[int]                # groups that may be shown
    k: int

    @property
    def enough(self) -> bool:
        return self.total.responses >= self.k


def _tally(db: Session, survey: Survey, scope: Scope, used: set[int]) -> _Tallied:
    k = survey.min_responses
    everything = repo.tallies(db, survey.id)
    if repo.count_texts(db).get(survey.id):  # figures that grow with every batch would show single texts
        for t in everything.values():
            t.sentiments.clear()
            t.topics.clear()
    wanted = _groups_in(survey, scope, used)
    shown = gr.visible({g: t.responses for g, t in everything.items()}, k)
    mine = {g: t for g, t in everything.items() if g in wanted}
    shown = gr.visible({g: t.responses for g, t in mine.items()}, k, among=shown)
    total = repo.Tally()
    for t in mine.values():
        total.include(t)
    return _Tallied(mine, total, {g: n for g, n in invited(survey).items() if g in wanted}, shown, k)


def _used(db: Session, scope: Scope) -> set[int]:
    return set() if scope.departments is None else {p.department_id for p in active_people(db)}


def results(db: Session, survey: Survey, scope: Scope) -> SurveyResults:
    """The caller has checked that the survey is closed."""
    t = _tally(db, survey, scope, _used(db, scope))
    k, names = t.k, {d.id: d.name for d in organization.list_departments(db)}
    text_counts = {g: sum(x.sentiments.values()) for g, x in t.groups.items()}
    moods_shown = gr.visible(text_counts, k, among=t.shown)
    topics = {topic for x in t.groups.values() for topic in x.topics}
    topic_shown = {topic: gr.visible({g: x.topics[topic] for g, x in t.groups.items()}, k, among=moods_shown)
                   for topic in topics}

    def top(tally: repo.Tally, allowed) -> list[TopicCount]:
        return [TopicCount(topic=x, count=n) for x, n in sorted(tally.topics.items(), key=lambda i: (-i[1], i[0]))
                if n >= k and allowed(x)]

    rows = []
    for g in sorted((g for g in t.people if g is not None), key=lambda g: names.get(g, "")):
        if g not in t.shown:
            rows.append(_hidden(g, names.get(g, "Former department"), t.people[g]))
            continue
        tally = t.groups[g]
        rows.append(GroupResult(
            department_id=g, name=names.get(g, "Former department"), suppressed=False,
            **_figures(survey, tally, t.people[g]), **_moods(tally, g in moods_shown),
            topics=top(tally, lambda x, g=g: g in topic_shown[x]), questions=_questions(survey, tally, False)))
    people = sum(t.people.values())
    total = _hidden(None, scope.label, people) if not t.enough else GroupResult(
        department_id=None, name=scope.label, suppressed=False, **_figures(survey, t.total, people),
        **_moods(t.total, sum(text_counts.values()) >= k), topics=top(t.total, lambda _x: True),
        questions=_questions(survey, t.total, True))
    return SurveyResults(survey_id=survey.id, title=survey.title, ended_on=ended_on(survey), min_responses=k,
                         scope=scope.label, total=total, departments=rows,
                         texts_to_analyse=repo.count_texts(db).get(survey.id, 0), lexicon_used=survey.lexicon_used)


def trend(db: Session, surveys: list[Survey], scope: Scope) -> list[TrendPoint]:
    points, used = [], _used(db, scope)
    for survey in surveys:
        t = _tally(db, survey, scope, used)
        if not t.people:
            continue  # the survey was for other departments
        figures = _figures(survey, t.total, sum(t.people.values()))
        moods = _moods(t.total, sum(t.total.sentiments.values()) >= t.k)
        points.append(TrendPoint(
            survey_id=survey.id, title=survey.title, ended_on=ended_on(survey), suppressed=not t.enough,
            **({key: figures[key] for key in ("score", "enps", "participation")}
               | {key: moods[key] for key in ("positive", "negative")} if t.enough
               else dict.fromkeys(("score", "enps", "participation", "positive", "negative")))))
    return points


# ---------- For other modules (FR-AI-24) ----------

def by_department(db: Session, surveys: list[Survey]) -> list[DepartmentEngagement]:
    """Averages over the surveys, weighted by responses. Every survey is protected on its own before they are added:
    five responses of two people in three surveys are not a group of five."""
    found: dict[int, list[GroupResult]] = defaultdict(list)
    for survey in surveys:
        for row in results(db, survey, Scope("", None)).departments:
            if not row.suppressed:
                found[row.department_id].append(row)

    def weighted(rows: list[GroupResult], key: str, digits: int | None) -> float | None:
        pairs = [(getattr(r, key), r.responses) for r in rows if getattr(r, key) is not None]
        return round(sum(v * n for v, n in pairs) / sum(n for _v, n in pairs), digits) if pairs else None

    return sorted((DepartmentEngagement(
        department_id=g, department_name=rows[0].name, surveys=len(rows), responses=sum(r.responses for r in rows),
        score=weighted(rows, "score", 1), enps=weighted(rows, "enps", None), positive=weighted(rows, "positive", 1),
        negative=weighted(rows, "negative", 1)) for g, rows in found.items()), key=lambda d: d.department_name)
