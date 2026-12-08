"""The explanation of a memo, written from pseudonymised factors only (FR-AI-16, NFR-PRV-13).

The model gets the factors, not the people: labels instead of names, no job, department or identifier of a person. It
cannot change the order or the options. Its text is checked against what it was given; when it mentions a number or a
person that was not there, or guesses a gender, the template writes the explanation instead.
"""

import json
import re

from sqlalchemy.orm import Session

from app.ai.decisions.schemas import Explanation, Factor, Point
from app.ai.llm import prompts
from app.ai.llm.fake import rule
from app.ai.llm.gateway import LLMGateway
from app.ai.llm.types import LLMReply, Task

_LABEL = re.compile(r"\bPerson [A-Z]{1,3}\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_GENDERED = re.compile(r"\b(he|she|him|his|her|hers|himself|herself)\b", re.IGNORECASE)


def build_input(question: str, subject: str, ranking: str, facts: list[Factor],
                options: list[tuple[str, list[Factor]]]) -> dict:
    """Everything that is sent besides the fixed instructions. ``subject`` and titles contain labels, not names."""
    return {"question": question, "subject": subject, "order_is_based_on": ranking,
            "facts": [f.model_dump() for f in facts],
            "options": [{"option": rank, "title": title, "factors": [f.model_dump() for f in factors]}
                        for rank, (title, factors) in enumerate(options, start=1)]}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUMBER.findall(text)}


def is_faithful(explanation: Explanation, given: dict) -> bool:
    source = json.dumps(given, ensure_ascii=False)
    text = " ".join([explanation.summary, *(p.text for p in explanation.points)])
    ranks = [p.option for p in explanation.points]
    return (_numbers(text) <= _numbers(source) and set(_LABEL.findall(text)) <= set(_LABEL.findall(source))
            and not _GENDERED.search(text)
            and len(ranks) == len(set(ranks)) and set(ranks) <= {o["option"] for o in given["options"]})


def _join(factors: list[dict], effect: str) -> str:
    return "; ".join(f"{f['label']}: {f['value'].rstrip('.')}" for f in factors if f["effect"] == effect)


def template(given: dict) -> Explanation:
    """The same explanation without a language model."""
    points = []
    for o in given["options"]:
        parts = [f"{intro} {found}." for intro, found in (("In favour –", _join(o["factors"], "for")),
                                                          ("To consider –", _join(o["factors"], "against"))) if found]
        points.append(Point(option=o["option"], text=_short(" ".join(parts) or "No strong signal in either direction.", 500)))
    first = given["options"][0]["title"]
    return Explanation(summary=_short(f"First option: {first}. The order is based on: {given['order_is_based_on']} "
                                      "Check the points to consider before you decide.", 900), points=points)


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


@rule(Task.EXPLANATION)
def offline(messages, _tools, _response_format) -> LLMReply:
    return LLMReply(text=template(json.loads(messages[-1]["content"])).model_dump_json())


def explain(db: Session, llm: LLMGateway, user, given: dict) -> tuple[Explanation, bool]:
    """The explanation and whether the template wrote it."""
    prompt = prompts.load("explanation")
    reply = llm.complete(db, user, Task.EXPLANATION, [
        {"role": "system", "content": prompt.text},
        {"role": "user", "content": json.dumps(given, ensure_ascii=False)}], schema=Explanation, prompt_id=prompt.id)
    if reply.offline:
        return reply.parsed, True
    if not is_faithful(reply.parsed, given):
        return template(given), True
    written = {p.option: p for p in reply.parsed.points}
    return Explanation(summary=reply.parsed.summary,
                       points=[written.get(p.option, p) for p in template(given).points]), False
