"""Read-only tools of the Copilot (FR-AI-03, FR-AI-04, AD-30).

The language model only chooses a tool. The tool calls the existing services with the signed-in user, so
their permission checks apply, and the result is put into a fixed template for the user. Results are never
sent to the model (AD-28). No tool has an argument that says whose data is read: "my" always means the user.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.copilot.schemas import Answer, Fact, Link
from app.config import Settings
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.organization import service as organization
from app.core_hr.payroll import service as payroll
from app.core_hr.requests import service as requests
from app.core_hr.team import service as team
from app.pagination import PageParams
from app.platform.roles import INTERNAL_ROLES, Role
from app.talent.learning import service as learning
from app.talent.recruitment import service as recruitment

LIST_SIZE = 8


@dataclass
class Context:
    db: Session
    settings: Settings
    user: Any  # the signed-in user: the only identity a tool ever uses

    @cached_property
    def me(self):
        """The user's own employee record; a clear error for accounts without one."""
        return employees.get_own(self.db, self.user)


class NoArguments(BaseModel):
    pass


@dataclass(frozen=True)
class ReadTool:
    name: str
    description: str  # for the model
    roles: tuple[str, ...]
    run: Callable[[Context, Any], Answer]
    args: type[BaseModel] = NoArguments


READ_TOOLS: dict[str, ReadTool] = {}


def read_tool(description: str, *roles: str, args: type[BaseModel] = NoArguments):
    def register(function):
        name = function.__name__
        READ_TOOLS[name] = ReadTool(name, description, roles or INTERNAL_ROLES, function, args)
        return function
    return register


def specification(name: str, description: str, args: type[BaseModel]) -> dict:
    """The tool as the chat-completions protocol describes it. No argument is required: the code asks the
    user for missing details instead of letting the model invent them."""
    properties = {field: {k: v for k, v in schema.items() if k not in ("title", "default")}
                  for field, schema in args.model_json_schema().get("properties", {}).items()}
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": properties}}}


# ---------- Formatting ----------

def day(value: date) -> str:
    return f"{value:%a} {value.day} {value:%b %Y}"


def period(start: date, end: date) -> str:
    return day(start) if start == end else f"{day(start)} – {day(end)}"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def money(value) -> str:
    return f"{value:,.2f} TRY"


def label(value: str) -> str:
    return str(value).replace("_", " ").capitalize()


# ---------- Everyone in the company: their own data (FR-AI-03) ----------

@read_tool("The user's own leave balances: how many days they have left.")
def my_leave_balance(ctx: Context, _args) -> Answer:
    year = date.today().year
    facts = []
    for b in leave.balances(ctx.db, ctx.user, ctx.me.id, year):
        used = f"{b.used} used, {b.pending} pending"
        if b.available is None:
            facts.append(Fact(label=b.name, value="No limit", detail=used))
        else:
            facts.append(Fact(label=b.name, value=f"{plural(b.available, 'day')} available",
                              detail=f"{b.entitlement} per year, {used}"))
    return Answer(kind="data", text=f"Your leave balances for {year}:", facts=facts,
                  link=Link(label="Open leave", href="/leave.html"))


@read_tool("The user's own leave requests and their status.")
def my_leave_requests(ctx: Context, _args) -> Answer:
    items, total = leave.search(ctx.db, ctx.user, PageParams(1, LIST_SIZE), mine=True)
    facts = [Fact(label=r.leave_type_name, value=label(r.status),
                  detail=f"{period(r.start_date, r.end_date)}, {plural(r.days, 'working day')}") for r in items]
    text = f"Your leave requests ({total}):" if total else "You have no leave requests."
    return Answer(kind="data", text=text, facts=facts, link=Link(label="Open leave", href="/leave.html"))


@read_tool("The user's own payslips: salary, net and gross pay, deductions.")
def my_payslips(ctx: Context, _args) -> Answer:
    items = sorted(payroll.my_payslips(ctx.db, ctx.user), key=lambda p: (p.year, p.month), reverse=True)
    link = Link(label="Open payslips", href="/payslips.html")
    if not items:
        return Answer(kind="data", text="You have no approved payslips yet.", link=link)
    last = payroll.payslip(ctx.db, ctx.user, items[0].id)
    facts = [Fact(label="Net pay", value=money(last.net)), Fact(label="Gross pay", value=money(last.gross)),
             Fact(label="Income tax", value=money(last.income_tax)),
             Fact(label="Social security", value=money(last.social_security))]
    facts += [Fact(label=payroll.period_name(p.year, p.month), value=money(p.net), detail="net, earlier payslip")
              for p in items[1:6]]
    return Answer(kind="data", text=f"Your latest payslip, {payroll.period_name(last.year, last.month)}:",
                  facts=facts, link=link)


@read_tool("The user's own HR requests (certificates, corrections, …) and their status.")
def my_hr_requests(ctx: Context, _args) -> Answer:
    items, total = requests.search(ctx.db, ctx.user, PageParams(1, LIST_SIZE), mine=True)
    facts = [Fact(label=r.subject, value=label(r.status),
                  detail=f"{requests.CATEGORY_NAMES[r.category]}, sent {day(r.created_at.date())}") for r in items]
    return Answer(kind="data", text=f"Your HR requests ({total}):" if total else "You have no HR requests.",
                  facts=facts, link=Link(label="Open HR requests", href="/requests.html"))


@read_tool("Trainings recommended for the user, based on their own skill gaps.")
def my_recommended_trainings(ctx: Context, _args) -> Answer:
    report = learning.gap_report(ctx.db, ctx.user, None, None)
    facts = [Fact(label=r.program.title, value=", ".join(r.closes),
                  detail=f"starts {day(r.program.start_date)}" if r.program.start_date else None)
             for r in report.recommendations[:LIST_SIZE]]
    text = (f"Trainings that close your skill gaps as {report.position_title}:" if facts
            else f"There is no open training for your skill gaps as {report.position_title}.")
    return Answer(kind="data", text=text, facts=facts, link=Link(label="Open learning", href="/learning.html"))


@read_tool("Open internal jobs the user can apply for.")
def open_internal_jobs(ctx: Context, _args) -> Answer:
    items = recruitment.internal_postings(ctx.db, ctx.user)
    facts = [Fact(label=p.title, value=p.department_name,
                  detail=" · ".join(x for x in (p.location, "you have applied" if p.applied else None) if x) or None)
             for p in items[:LIST_SIZE]]
    text = f"Open internal jobs ({len(items)}):" if items else "There are no open internal jobs."
    return Answer(kind="data", text=text, facts=facts, link=Link(label="Open job board", href="/jobs.html"))


# ---------- Managers: their direct reports (FR-AI-04) ----------

@read_tool("The manager's own team today: who is checked in and who is on leave.", Role.MANAGER)
def my_team_today(ctx: Context, _args) -> Answer:
    view = team.my_team(ctx.db, ctx.settings, ctx.user)
    facts = [Fact(label=m.employee.full_name, detail=m.employee.position_title,
                  value="On leave" if m.on_leave else "Checked in" if m.today else "Not checked in")
             for m in view.members]
    text = (f"Your team today: {view.present} checked in, {view.on_leave} on leave, {len(view.members)} in total."
            if facts else "Nobody reports to you.")
    return Answer(kind="data", text=text, facts=facts, link=Link(label="Open my team", href="/team.html"))


@read_tool("Leave requests of the manager's own team that wait for a decision.", Role.MANAGER)
def pending_team_leave(ctx: Context, _args) -> Answer:
    # Asked per direct report: a manager who also has the HR role sees only the team here, too.
    ids = [e.id for e in employees.direct_reports(ctx.db, ctx.me)]
    items = []
    for employee_id in leave.pending_by_employee(ctx.db, ids) if ids else {}:
        items += leave.search(ctx.db, ctx.user, PageParams(1, 50), status="pending", employee_id=employee_id)[0]
    items.sort(key=lambda r: (r.start_date, r.id))
    facts = [Fact(label=r.employee_name, value=f"{r.leave_type_name}, {plural(r.days, 'day')}",
                  detail=period(r.start_date, r.end_date)) for r in items]
    text = f"Leave requests of your team waiting for you ({len(items)}):" if items \
        else "No leave request of your team is waiting."
    return Answer(kind="data", text=text, facts=facts, link=Link(label="Open my team", href="/team.html"))


# ---------- HR, payroll, executives: totals only (FR-AI-04) ----------

@read_tool("Company headcount and vacancies per department (totals only).", Role.HR, Role.EXECUTIVE)
def headcount(ctx: Context, _args) -> Answer:
    report = organization.headcount_report(ctx.db)
    facts = [Fact(label=d.name, value=f"{d.actual} of {d.planned}", detail=f"{d.vacant} vacant")
             for d in report.departments]
    return Answer(kind="data", text=f"Headcount: {report.actual} of {report.planned} planned, {report.vacant} vacant.",
                  facts=facts, link=Link(label="Open organization", href="/organization.html"))


@read_tool("HR's open work: number of pending leave requests and open HR requests.", Role.HR)
def hr_workload(ctx: Context, _args) -> Answer:
    one = PageParams(1, 1)  # only the totals are used
    facts = [Fact(label="Leave requests waiting for a decision",
                  value=str(leave.search(ctx.db, ctx.user, one, status="pending")[1])),
             Fact(label="New HR requests", value=str(requests.search(ctx.db, ctx.user, one, status="open")[1])),
             Fact(label="HR requests in progress",
                  value=str(requests.search(ctx.db, ctx.user, one, status="in_progress")[1]))]
    return Answer(kind="data", text="Open work in HR:", facts=facts,
                  link=Link(label="Open HR requests", href="/requests.html"))


@read_tool("Status and totals of the latest payroll runs.", Role.PAYROLL)
def payroll_runs(ctx: Context, _args) -> Answer:
    runs = sorted(payroll.list_runs(ctx.db), key=lambda r: (r.year, r.month), reverse=True)[:3]
    facts = [Fact(label=payroll.period_name(r.year, r.month), value=label(r.status),
                  detail=f"{plural(r.employee_count, 'payslip')}, net total {money(r.total_net)}") for r in runs]
    return Answer(kind="data", text="The latest payroll runs:" if runs else "There is no payroll run yet.",
                  facts=facts, link=Link(label="Open payroll", href="/payroll.html"))


# ---------- Frequently asked questions about the system ----------

HELP = {
    "what_can_you_do": (
        "I answer questions about company policies with their sources, show your own leave, payslips, HR requests, "
        "recommended trainings and open internal jobs, and prepare requests for you. Managers can also ask about "
        "their team. Nothing is sent or changed until you press Confirm.", None),
    "request_leave": (
        "Tell me the kind of leave and the dates, for example “I want annual leave on 15 January”, and I prepare "
        "the request. You can also use the leave page.", Link(label="Open leave", href="/leave.html")),
    "confirm_action": (
        "Please use the Confirm or Cancel button on the card; I cannot confirm an action for you. To change "
        "something, tell me what should be different.", None),
    "change_personal_data": (
        "You can change your phone, address and IBAN yourself in your profile. For other personal data, send an "
        "HR request.", Link(label="Open my profile", href="/employee.html")),
    "change_password": (
        "You can change your password on your account page.", Link(label="Open account", href="/account.html")),
    "contact_hr": (
        "Send an HR request: tell me what you need and I prepare it, or use the requests page. HR answers there "
        "and you get a notification.", Link(label="Open HR requests", href="/requests.html")),
}


class HelpArgs(BaseModel):
    topic: Literal["what_can_you_do", "request_leave", "confirm_action", "change_personal_data", "change_password",
                   "contact_hr"] = "what_can_you_do"


@read_tool("Help with this system, greetings, and how to confirm a prepared action.", args=HelpArgs)
def system_help(_ctx: Context, args: HelpArgs) -> Answer:
    text, link = HELP[args.topic]
    return Answer(kind="help", text=text, link=link)
