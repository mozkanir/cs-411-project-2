"""Answers Copilot questions without a language model (FR-AI-07, NFR-REL-05).

The rules see the same redacted message as a model and give the same kinds of answers: a tool call found by
keywords, or the best policy passage with its source. They also are the deterministic model of the tests.
Everything after that – permissions, cards, confirmation – is the same code as with a real model.
"""

import re
from datetime import date

from app.ai.copilot.prompting import NO_ACCESS, NO_ANSWER, Request, read
from app.ai.dates import DAYS, MONTHS, find_dates
from app.ai.llm.fake import rule
from app.ai.llm.types import LLMReply, Task, ToolCall

NUMBERS = {"one": 1, "a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}


def _count(text: str) -> int | None:
    m = re.search(r"\b(\d{1,3}|" + "|".join(NUMBERS) + r")\s+(?:working |business )?days?\b(?! off on)", text.lower())
    if not m:
        return None
    return NUMBERS.get(m[1]) or int(m[1])


# ---------- Arguments of the actions ----------

def _leave(text: str, today: date) -> dict:
    lower, args = text.lower(), {}
    kind = re.search(r"\b(annual|sick|unpaid)\b", lower)
    if kind or re.search(r"\b(vacation|holiday|days? off)\b", lower):
        args["leave_type"] = kind[1] if kind else "annual"
    dates, count = find_dates(text, today), _count(text)
    if dates:
        args["start_date"] = dates[0].isoformat()
        if len(dates) > 1:
            args["end_date"] = dates[1].isoformat()
        elif count is None and re.search(r"\b(on|for|today|tomorrow)\b", lower) and "from" not in lower:
            count = 1
    if count and len(dates) < 2:
        args["days"] = count
    return args


def _hr_request(text: str, _today: date) -> dict:
    lower = text.lower()
    category = ("salary_certificate" if re.search(r"salary (certificate|letter)", lower)
                else "employment_certificate" if re.search(r"certificate|employment letter", lower)
                else "attendance_correction" if re.search(r"check-?(in|out)|attendance", lower)
                else "document_update" if "document" in lower else "other")
    args = {"category": category, "details": text.strip()}
    if category == "other":
        args["subject"] = " ".join(text.split())[:80]
    return args


_NAME = r"(Person [A-Z]{1,3}\b|E\d{5}\b|[^\W\d_a-zçğıöşü][\w'’-]*(?: [^\W\d_a-zçğıöşü][\w'’-]*)*)"
_NOT_NAMES = {"Approve", "Reject", "Decline", "Terminate", "Dismiss", "Please", "The", "I", "Leave", "Request", "End",
              "Employment", "Of"} | {w.capitalize() for w in MONTHS + DAYS}


def _name(text: str) -> str | None:
    for match in re.finditer(_NAME, text):
        parts = [p for p in re.sub(r"['’]s?(?= |$)", "", match[0]).split() if p not in _NOT_NAMES]
        if parts:
            return " ".join(parts)
    return None


def _decision(text: str, today: date) -> dict:
    lower, args = text.lower(), {}
    if re.search(r"\b(reject|decline|refuse|deny)\b", lower):
        args["decision"] = "reject"
    elif re.search(r"\bapprove\b", lower):
        args["decision"] = "approve"
    if name := _name(text):
        args["employee"] = name
    if dates := find_dates(text, today):
        args["start_date"] = dates[0].isoformat()
    return args


def _termination(text: str, today: date) -> dict:
    args = {}
    if name := _name(text):
        args["employee"] = name
    if dates := find_dates(text, today):
        args["termination_date"] = dates[0].isoformat()
    return args


ARGUMENTS = {"request_leave": _leave, "create_hr_request": _hr_request, "decide_team_leave": _decision,
             "terminate_employee": _termination}

# ---------- Intents, in the order in which they are tried ----------

_ASKS_HOW = re.compile(r"^\W*(how|what|where|when|who|which|why|can i|may i|am i|is |are |does |do )", re.IGNORECASE)
_CORRECTS = re.compile(r"\b(no|not|instead|make it|change|rather|actually|only|i meant)\b", re.IGNORECASE)
_OTHERS = re.compile(
    r"\b(?!what|that|it|here|there|who|today|let)(?:\w+['’]s|his|their|everyone|everybody|all employees|colleagues?)"
    r"(?: \w+){0,3} (salary|salaries|pay|payslips?|payroll|iban|leave|balance|address|phone|reviews?|ratings?|risk)\b"
    r"|\b(salary|salaries|payslips?|iban|balance|address|phone number|national id)\b.* (?:of|for) "
    r"(?!my\b|me\b|the last|this|last|an?\b|\d)\w+", re.IGNORECASE)

ACTION_INTENTS = [
    ("terminate_employee", r"\b(terminate|dismiss|fire|offboard)\b|\bend the employment\b"),
    ("decide_team_leave", r"\b(approve|reject|decline|deny)\b"),
    ("create_hr_request", r"\b(need|want|request|order|like|send|ask hr)\b.*(certificate|letter|document|correction)"
                          r"|\bask hr\b|\bhr request (to|for|about)\b"),
    ("request_leave", r"\b(request|take|book|apply|need|want|like|submit|put in)\b.*\b(leave|days? off|vacation|holiday)\b"),
]

READ_INTENTS = [
    ("pending_team_leave", r"\b(pending|waiting|open)\b.*\b(approvals?|leave|requests?)\b.*\bteam\b"
                           r"|\bteam\b.*\b(pending|waiting)\b|\bpending (leave )?approvals?\b|\bwaiting for my\b"),
    ("my_team_today", r"\bmy team\b|\bwho is (on leave|in|absent|away|off)\b"),
    ("hr_workload", r"\b(workload|open work)\b|\bhow many\b.*\b(hr|leave) requests\b"),
    ("payroll_runs", r"\bpayroll (run|status|total)s?\b"),
    ("headcount", r"\b(headcount|vacanc(y|ies)|how many (people|employees))\b"),
    ("my_leave_balance", r"\b(leave|vacation|holiday|days?)\b.*\b(left|remaining|balance|available|do i (still )?have)\b"
                         r"|\b(leave|vacation) balances?\b|\bremaining (leave|days)\b"),
    ("my_leave_requests", r"\bmy\b.*\bleave (requests?|status|applications?)\b|\bmy (leave|vacation)\b.*\bapproved\b"),
    ("my_hr_requests", r"\bmy\b.*\b(hr )?requests?\b"),
    ("my_payslips", r"\bpay ?slips?\b|\bmy (salary|net pay|gross|pay|wage)\b|\b(earn|paid) last month\b"),
    ("my_recommended_trainings", r"\b(trainings?|courses?|learn)\b.*\b(recommend\w*|suggest\w*|should|for me)\b"
                                 r"|\brecommend\w*\b.*\b(trainings?|courses?)\b"),
    ("open_internal_jobs", r"\b(internal|open) (jobs?|positions?|postings?)\b|\bjob board\b"),
]

HELP_INTENTS = [
    ("confirm_action", r"^\W*(yes|ok(ay)?|confirm( it)?|do it|go ahead|send it)\W*$"),
    ("request_leave", r"\bhow\b.*\b(request|apply for|book|take)\b.*\b(leave|vacation|days? off)\b"),
    ("change_password", r"\bpassword\b"),
    ("change_personal_data", r"\b(change|update)\b.*\b(iban|address|phone|bank account|personal data)\b"),
    ("contact_hr", r"\b(contact|reach|talk to)\b.*\bhr\b"),
    ("what_can_you_do", r"^\W*(hi|hello|hey|help|good (morning|afternoon))\b\W*$|\bwhat can you do\b|\bwho are you\b"),
]


def _match(intents, text: str, offered: set[str] | None = None) -> str | None:
    return next((name for name, pattern in intents
                 if (offered is None or name in offered) and re.search(pattern, text, re.IGNORECASE)), None)


def _call(name: str, **arguments) -> LLMReply:
    return LLMReply(tool_calls=[ToolCall(name, arguments)])


def decide(request: Request, offered: set[str], today: date) -> LLMReply:
    text = request.question
    if topic := _match(HELP_INTENTS, text):
        return _call("system_help", topic=topic)

    asks_how = _ASKS_HOW.search(text)
    action = None if asks_how else _match(ACTION_INTENTS, text, offered)
    if request.proposal and not asks_how and request.proposal["tool"] in offered:
        tool = request.proposal["tool"]
        if action in (None, tool) and _CORRECTS.search(text) and tool != "create_hr_request":
            changes = ARGUMENTS[tool](text, today)
            if "No" == changes.get("employee"):
                del changes["employee"]
            if changes:
                return _call(tool, **{**request.proposal["arguments"], **changes})
    if action:
        return _call(action, **ARGUMENTS[action](text, today))
    if _OTHERS.search(text):
        return LLMReply(text=NO_ACCESS)
    if tool := _match(READ_INTENTS, text, offered):
        return _call(tool)
    # "From 15 to 16 January": the details the Copilot asked for after "I want annual leave".
    if request.earlier and not asks_how and find_dates(text, today):
        started = f"{request.earlier[-1]} {text}"
        action = None if _ASKS_HOW.search(started) else _match(ACTION_INTENTS, started, offered)
        if action:
            return _call(action, **ARGUMENTS[action](started, today))
    if request.passages:
        return LLMReply(text=f"{request.passages[0]} [1]")
    return LLMReply(text=NO_ANSWER)


@rule(Task.COPILOT)
def offline(messages, tools, _response_format) -> LLMReply:
    return decide(read(messages[-1]["content"]), {t["function"]["name"] for t in tools or []}, date.today())
