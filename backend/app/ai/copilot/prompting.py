"""What one Copilot question looks like for the model (AD-28, AD-30).

One call per question: the passages found by the retriever, the open proposal (tool and arguments only), the
last questions of the user, and the new question. Answers are never sent again, because they may contain tool
results such as balances or pay.
"""

import json
import re
from dataclasses import dataclass, field

from app.ai.copilot.retrieval import Passage

NO_ANSWER = "NO_ANSWER"  # the passages do not contain the answer
NO_ACCESS = "NO_ACCESS"  # someone else's personal data was asked for


@dataclass
class Request:
    question: str
    earlier: list[str] = field(default_factory=list)
    proposal: dict | None = None
    passages: list[str] = field(default_factory=list)  # the text of each passage, best first


def render(question: str, earlier: list[str], proposal: dict | None, passages: list[Passage]) -> str:
    blocks = [f"[{n}] {p.title}{f' – {p.heading}' if p.heading else ''}\n{p.text}" for n, p in enumerate(passages, 1)]
    return "\n".join([
        "<passages>", "\n\n".join(blocks) or "(none)", "</passages>",
        "<open_proposal>", json.dumps(proposal, ensure_ascii=False) if proposal else "(none)", "</open_proposal>",
        "<earlier_questions>", "\n".join(" ".join(q.split()) for q in earlier) or "(none)", "</earlier_questions>",
        "<question>", question, "</question>"])


_FORMAT = re.compile(r"<passages>\n(.*?)\n</passages>\n<open_proposal>\n(.*?)\n</open_proposal>\n"
                     r"<earlier_questions>\n(.*?)\n</earlier_questions>\n<question>\n(.*)\n</question>\Z", re.DOTALL)


def read(text: str) -> Request:
    """The inverse of ``render``, for the offline rules."""
    match = _FORMAT.match(text)
    if match is None:
        return Request(question=text)
    passages, proposal, earlier, question = match.groups()
    return Request(
        question=question,
        earlier=[] if earlier == "(none)" else earlier.split("\n"),
        proposal=None if proposal == "(none)" else json.loads(proposal),
        passages=[] if passages == "(none)" else
        [block.partition("\n")[2] for block in re.split(r"\n\n(?=\[\d+\] )", passages)])
