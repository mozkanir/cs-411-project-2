"""Finds the policy passages that fit a question (FR-AI-01, AD-29).

``Retriever`` is a strategy: the shipped one is BM25 in plain Python, which needs no model, no GPU and no
extra service, and keeps policies and questions inside the system. An embedding retriever could be added to
``RETRIEVERS`` and chosen in config.yaml.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from threading import Lock
from typing import Protocol

from sqlalchemy.orm import Session

from app.ai.copilot import repository as repo
from app.config import CopilotConfig
from app.database import fold


@dataclass(frozen=True)
class Passage:
    document_id: int
    title: str
    heading: str
    text: str


class Retriever(Protocol):
    def search(self, query: str, limit: int) -> list[Passage]:
        """The passages relevant to the query, best first; none when nothing is relevant."""


# ---------- Splitting documents into passages ----------

_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")


def split(content: str, max_chars: int) -> list[tuple[str, str]]:
    """(heading, text) passages: one section each, long sections cut between paragraphs or sentences."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in content.splitlines():
        heading = _HEADING.match(line)
        if heading:
            sections.append((heading.group(1)[:200], []))
        else:
            sections[-1][1].append(line)
    passages = []
    for heading, lines in sections:
        current = ""
        for piece in _pieces("\n".join(lines), max_chars):
            if current and len(current) + len(piece) + 1 > max_chars:
                passages.append((heading, current))
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
        if current:
            passages.append((heading, current))
    return passages


def _pieces(text: str, max_chars: int):
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if len(paragraph) <= max_chars:
            if paragraph:
                yield paragraph
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n", paragraph):
            for start in range(0, len(sentence), max_chars):
                yield sentence[start:start + max_chars]


# ---------- Words ----------

STOP_WORDS = frozenset("""
a about after all also am an and any are as at be been before being but by can could did do does doing for from get
give gives given had has have he hello help her hi him his how i if in into is it its know like long many may me mean
might much must my need no not of on or our out per please policy policies rule rules shall she should so some tell
than thank thanks that the their them then there these they this those to us use want was we were what when where
which who whom why will with would you your company work
""".split())

# Words people use for the words in policies.
SYNONYMS = {"vacation": "leave", "holidays": "leave", "pto": "leave", "wfh": "remote", "home": "remote",
            "ill": "sick", "illness": "sick", "sickness": "sick", "doctor": "medical", "reimburse": "expense",
            "reimbursement": "expense", "refund": "expense", "salary": "pay", "perks": "benefit"}


def _stem(word: str) -> str:
    """Cut the common English endings, so that "expenses" finds "expense" and "submitted" finds "submit"."""
    for ending in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "als", "al", "ed", "es", "s", "e", "y"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            return word[:-1] if ending in ("ed", "ing", "ings") and word[-1] == word[-2] else word
    return word


def words(text: str) -> list[str]:
    result = []
    for word in re.findall(r"[^\W_]+", fold(text)):
        if word not in STOP_WORDS:
            result.append(_stem(SYNONYMS.get(word, word)))
    return result


# ---------- BM25 ----------

class BM25Retriever:
    """Okapi BM25. A passage counts as relevant when it covers enough of the question's meaning, i.e. of
    the weight (inverse document frequency) of its words; BM25 scores alone have no absolute scale."""

    K1, B = 1.5, 0.75

    def __init__(self, passages: list[Passage], min_relevance: float):
        self.passages, self.min_relevance = passages, min_relevance
        # Words of the title and the heading count more: they say what a passage is about.
        counts = [Counter(words(f"{p.title} {p.heading} {p.heading} {p.text}")) for p in passages]
        self._lengths = [sum(c.values()) for c in counts]
        self._average = sum(self._lengths) / len(passages) if passages else 1
        self._postings: dict[str, list[tuple[int, int]]] = {}
        for i, count in enumerate(counts):
            for word, n in count.items():
                self._postings.setdefault(word, []).append((i, n))

    def _idf(self, word: str) -> float:
        found = len(self._postings.get(word, ())) or 1  # an unknown word weighs as much as a rare one
        return math.log(1 + (len(self.passages) - found + 0.5) / (found + 0.5))

    def search(self, query: str, limit: int) -> list[Passage]:
        wanted = set(words(query))
        if not wanted or not self.passages:
            return []
        weights = {word: self._idf(word) for word in wanted}
        scores, covered = Counter(), Counter()
        for word, weight in weights.items():
            for i, n in self._postings.get(word, ()):
                norm = self.K1 * (1 - self.B + self.B * self._lengths[i] / self._average)
                scores[i] += weight * n * (self.K1 + 1) / (n + norm)
                covered[i] += weight
        needed = self.min_relevance * sum(weights.values())
        best = sorted((i for i in scores if covered[i] >= needed), key=lambda i: (-scores[i], i))
        return [self.passages[i] for i in best[:limit]]


RETRIEVERS = {"bm25": BM25Retriever}


class PolicyIndex:
    """Keeps the retriever in memory and builds it again after a policy changed."""

    def __init__(self, config: CopilotConfig):
        self.config = config
        self._lock = Lock()
        self._revision: tuple | None = None
        self._retriever: Retriever | None = None

    def search(self, db: Session, query: str) -> list[Passage]:
        revision = repo.policy_revision(db)
        with self._lock:
            if self._retriever is None or revision != self._revision:
                passages = [Passage(c.document_id, c.document.title, c.heading, c.text)
                            for c in repo.active_chunks(db)]
                self._retriever = RETRIEVERS[self.config.retriever](passages, self.config.min_relevance)
                self._revision = revision
            retriever = self._retriever
        return retriever.search(query, self.config.passages)
