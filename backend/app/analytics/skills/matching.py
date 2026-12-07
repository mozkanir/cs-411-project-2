"""Skills and talent intelligence as pure functions (feature 3.2.4, AD-22).

Like the dashboard formulas (``kpis.py``) and the forecast models (``forecast.py``), nothing here reads
the database: the service gathers the competency catalog, the required levels of positions, the assessed
levels of people and the open trainings through the talent services, and these functions turn them into
gaps, coverage, matches and recommendations. Every number can be explained with one rule.

Definitions (levels run from 1 Beginner to 5 Expert, AD-12):
- *Readiness* of a person for a position = the average, over the position's required competencies, of
  min(level held, level required) ÷ level required, in percent. It is the formula of
  ``talent.competencies.readiness`` (career paths, skill gaps), so every page gives the same number.
  A person is *ready now* from ``ready_now`` %, *ready soon* from ``ready_soon`` %.
- A *gap* is a required competency held below the required level; *gap levels* add up the missing levels.
- *Coverage* of a competency = people who reach the level their role requires ÷ people whose role
  requires it. Below ``shortage_coverage`` % the competency is *short*.
- An *expert* holds a competency at ``expert_level`` or more. A needed competency with fewer than
  ``min_experts`` experts has a *thin bench*: one resignation can take the know-how away.
- A needed competency with at most twice ``min_experts`` experts is *scarce*: losing one expert to
  attrition matters (3.2.3 tells which experts have a high risk).
- Matching proposes moves at the same grade or above: a person is not matched with a role whose grade
  (``L1`` … ``L5``, ``C`` for C-level) is below the grade of their own position.
- A training *closes* a gap level when it brings a person who needs the competency to a higher level,
  never beyond what the role requires (the rule of ``learning.recommend_trainings``).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

Levels = dict[int, int]  # {competency_id: level}


# ---------- One person against one position ----------

@dataclass(frozen=True)
class Fit:
    readiness: int                                   # percent of the required levels held
    met: int                                         # requirements fully met
    total: int                                       # requirements of the position
    gap_levels: int                                  # missing levels, added up
    gaps: dict[int, tuple[int, int]] = field(default_factory=dict)  # {competency: (required, held)} unmet only


def fit(required: Levels, current: Levels) -> Fit:
    """How well ``current`` levels cover the ``required`` levels of a position."""
    if not required:
        return Fit(100, 0, 0, 0, {})
    gaps = {c: (need, current.get(c, 0)) for c, need in required.items() if current.get(c, 0) < need}
    share = sum(min(current.get(c, 0), need) / need for c, need in required.items()) / len(required)
    return Fit(readiness=round(100 * share), met=len(required) - len(gaps), total=len(required),
               gap_levels=sum(need - held for need, held in gaps.values()), gaps=gaps)


def band(readiness: int, ready_now: int, ready_soon: int) -> str:
    if readiness >= ready_now:
        return "ready_now"
    return "ready_soon" if readiness >= ready_soon else "develop"


def strengths(required: Levels, current: Levels, expert_level: int) -> list[tuple[int, int, int | None]]:
    """(competency, level, required or None) where a person is an expert or above what the role asks."""
    out = [(c, lvl, required.get(c)) for c, lvl in current.items()
           if lvl >= expert_level or (c in required and lvl > required[c])]
    return sorted(out, key=lambda x: (-x[1], -(x[1] - (x[2] or 0))))


# ---------- A group of people ----------

@dataclass
class CompetencyStats:
    needed: int = 0         # people whose role requires the competency
    met: int = 0            # … and who reach the required level
    gap_levels: int = 0
    level_sum: int = 0      # levels held by the people who need it (for the average)
    required_sum: int = 0
    experts: int = 0        # anyone in the group at the expert level
    holders: int = 0        # anyone in the group with an assessed level

    @property
    def gap_people(self) -> int:
        return self.needed - self.met

    def coverage(self) -> float | None:
        return round(100 * self.met / self.needed, 1) if self.needed else None

    def average(self) -> float | None:
        return round(self.level_sum / self.needed, 1) if self.needed else None

    def required_average(self) -> float | None:
        return round(self.required_sum / self.needed, 1) if self.needed else None


def competency_stats(people: Iterable[tuple[Levels, Levels]], expert_level: int) -> dict[int, CompetencyStats]:
    """Per competency, for a group of (required levels of the person's role, levels held) pairs."""
    stats: dict[int, CompetencyStats] = {}
    for required, current in people:
        for c, need in required.items():
            s = stats.setdefault(c, CompetencyStats())
            held = current.get(c, 0)
            s.needed += 1
            s.level_sum += held
            s.required_sum += need
            if held >= need:
                s.met += 1
            else:
                s.gap_levels += need - held
        for c, held in current.items():
            s = stats.setdefault(c, CompetencyStats())
            s.holders += 1
            if held >= expert_level:
                s.experts += 1
    return stats


def is_short(stats: CompetencyStats, shortage_coverage: float) -> bool:
    coverage = stats.coverage()
    return coverage is not None and coverage < shortage_coverage


def thin_bench(stats: CompetencyStats, min_experts: int) -> bool:
    return stats.needed > 0 and stats.experts < min_experts


def scarce(stats: CompetencyStats, min_experts: int) -> bool:
    return stats.needed > 0 and stats.experts <= 2 * min_experts


def readiness_summary(fits: list[Fit]) -> tuple[float | None, int, int, int]:
    """(average readiness, people fully ready, people with a gap, gap levels) of people with requirements."""
    rated = [f for f in fits if f.total]
    if not rated:
        return None, 0, 0, 0
    return (round(sum(f.readiness for f in rated) / len(rated), 1), sum(1 for f in rated if not f.gaps),
            sum(1 for f in rated if f.gaps), sum(f.gap_levels for f in rated))


# ---------- Trainings ----------

def closes(gained: Levels, required: Levels, current: Levels) -> list[tuple[int, int, int]]:
    """(competency, from, to) for the gap levels a training closes for one person."""
    out = []
    for c, reach in gained.items():
        need, held = required.get(c, 0), current.get(c, 0)
        new = min(reach, need)
        if new > held:
            out.append((c, held, new))
    return out


def training_impact(gained: Levels, people: Iterable[tuple[Levels, Levels]]) -> tuple[int, int]:
    """(gap levels closed, people helped) if everybody in ``people`` attended the training."""
    levels = helped = 0
    for required, current in people:
        closed = sum(new - old for _c, old, new in closes(gained, required, current))
        if closed:
            levels += closed
            helped += 1
    return levels, helped


# ---------- Strategic skill targets ----------

def target_progress(levels: dict[int, Levels], members: Iterable[int], competency_id: int, level: int,
                    in_training: set[int]) -> tuple[int, int, int]:
    """(people at the level now, people below it in a training that reaches it, people one level below)."""
    have = training = close = 0
    for e in members:
        held = levels.get(e, {}).get(competency_id, 0)
        if held >= level:
            have += 1
        elif e in in_training:
            training += 1
        elif held == level - 1:
            close += 1
    return have, training, close


def target_status(have: int, in_training: int, needed: int, due: date, today: date) -> str:
    if have >= needed:
        return "met"
    if due < today:
        return "overdue"
    return "on_track" if have + in_training >= needed else "behind"


# ---------- Matching people with roles ----------

def match_key(readiness: int, gap_levels: int, rating: int | None, on_path: bool, name: str) -> tuple:
    """Best first: readiness, then fewer missing levels, a career-path step, the latest rating, the name."""
    return (-readiness, gap_levels, not on_path, -(rating or 0), name)


def next_steps(paths: Iterable[list[int]], position_id: int, steps: int = 2) -> set[int]:
    """Positions one or two steps after ``position_id`` on any career path (lists of position ids)."""
    out: set[int] = set()
    for order in paths:
        if position_id in order:
            i = order.index(position_id)
            out.update(order[i + 1:i + 1 + steps])
    return out


def grade_rank(grade: str | None) -> int | None:
    """"L1" … "L5" → 1 … 5 and "C" (C-level) → 6; other grades are not compared."""
    if not grade:
        return None
    grade = grade.strip().upper()
    if grade == "C":
        return 6
    return int(grade[1:]) if grade[0] == "L" and grade[1:].isdigit() else None


def step_down(current_grade: str | None, target_grade: str | None) -> bool:
    """True when the target role is graded below the person's current role."""
    current, target = grade_rank(current_grade), grade_rank(target_grade)
    return current is not None and target is not None and target < current
