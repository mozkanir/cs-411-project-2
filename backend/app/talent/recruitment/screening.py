"""CV screening: the match score of an application (FR-TAL-03, AD-13).

The score is calculated by a ``Screener`` (Strategy pattern). The default one is
rule-based and explainable: for every competency the position requires, the
applicant gets credit for the share of the required level they have, capped at 100 %.

    score = 100 × average over required competencies of min(applicant level, required) / required

Module 4 can replace it with an AI-based screener through ``set_screener``.
"""

from typing import Protocol


class Screener(Protocol):
    def score(self, applicant: dict[int, int], required: dict[int, int]) -> float | None:
        """Match score from 0 to 100, or ``None`` when the position has no requirements."""


class RuleBasedScreener:
    def score(self, applicant: dict[int, int], required: dict[int, int]) -> float | None:
        if not required:
            return None
        credit = sum(min(applicant.get(cid, 0), level) / level for cid, level in required.items())
        return round(100 * credit / len(required), 1)


_screener: Screener = RuleBasedScreener()


def set_screener(screener: Screener) -> None:
    global _screener
    _screener = screener


def reset_screener() -> None:
    set_screener(RuleBasedScreener())


def score(applicant: dict[int, int], required: dict[int, int]) -> float | None:
    return _screener.score(applicant, required)
