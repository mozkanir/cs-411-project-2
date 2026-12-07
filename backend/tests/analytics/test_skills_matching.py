"""Skills intelligence formulas (feature 3.2.4, AD-22): pure functions, tested with hand-made levels."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.analytics.skills import matching as mt
from app.config import SkillsConfig
from app.talent.competencies.service import readiness

PY, SQL, CLOUD = 1, 2, 3


def test_fr_anl_23_readiness_is_the_formula_of_the_talent_module():
    required = {PY: 4, SQL: 2}
    for current in ({}, {PY: 2}, {PY: 4, SQL: 2}, {PY: 5, SQL: 1}, {SQL: 5}):
        assert mt.fit(required, current).readiness == readiness(required, current)
    f = mt.fit(required, {PY: 2, SQL: 3})
    assert (f.readiness, f.met, f.total, f.gap_levels, f.gaps) == (75, 1, 2, 2, {PY: (4, 2)})
    assert mt.fit({}, {PY: 1}).readiness == 100


def test_fr_anl_23_bands_and_grades():
    assert [mt.band(r, 90, 70) for r in (95, 90, 80, 70, 69)] == ["ready_now"] * 2 + ["ready_soon"] * 2 + ["develop"]
    assert mt.step_down("L5", "L4") and not mt.step_down("L3", "L4") and not mt.step_down("L4", "L4")
    assert mt.step_down("C", "L5") and not mt.step_down(None, "L1") and not mt.step_down("Senior", "L1")
    assert mt.next_steps([[10, 11, 12, 13]], 11) == {12, 13} and mt.next_steps([[10, 11]], 99) == set()
    ranked = sorted([mt.match_key(80, 2, 3, False, "B"), mt.match_key(80, 2, 5, False, "C"),
                     mt.match_key(80, 2, 3, True, "D"), mt.match_key(90, 4, None, False, "A")])
    assert [k[-1] for k in ranked] == ["A", "D", "C", "B"]  # readiness, then career step, then rating


def test_fr_anl_21_competency_stats_coverage_experts_and_bench():
    people = [({PY: 3}, {PY: 4, CLOUD: 5}), ({PY: 3}, {PY: 1}), ({PY: 3, SQL: 2}, {PY: 3}), ({}, {PY: 5})]
    stats = mt.competency_stats(people, expert_level=4)
    py = stats[PY]
    assert (py.needed, py.met, py.gap_people, py.gap_levels, py.experts, py.holders) == (3, 2, 1, 2, 2, 4)
    assert py.coverage() == 66.7 and py.average() == 2.7 and mt.is_short(py, 75) and not mt.is_short(py, 60)
    assert stats[SQL].coverage() == 0.0 and mt.thin_bench(stats[SQL], 2)
    assert not mt.thin_bench(stats[CLOUD], 2)  # nobody needs it
    assert mt.scarce(stats[PY], 1) and not mt.scarce(stats[PY], 0)
    fits = [mt.fit(r, c) for r, c in people]
    assert mt.readiness_summary(fits) == (round((100 + 33 + 50) / 3, 1), 1, 2, 4)


def test_fr_anl_22_training_closes_gaps_only_up_to_the_required_level():
    assert mt.closes({PY: 5}, {PY: 3}, {PY: 1}) == [(PY, 1, 3)]
    assert mt.closes({PY: 5, CLOUD: 3}, {PY: 3}, {PY: 4}) == []  # no gap; Cloud is not required
    people = [({PY: 3}, {PY: 1}), ({PY: 3}, {PY: 2}), ({PY: 3}, {PY: 3})]
    assert mt.training_impact({PY: 4}, people) == (3, 2)


def test_fr_anl_25_target_progress_and_status():
    levels = {1: {CLOUD: 3}, 2: {CLOUD: 2}, 3: {CLOUD: 1}, 4: {CLOUD: 2}, 5: {}}
    assert mt.target_progress(levels, [1, 2, 3, 4, 5], CLOUD, 3, in_training={2}) == (1, 1, 1)
    today = date(2026, 6, 1)
    assert mt.target_status(5, 0, 5, date(2026, 1, 1), today) == "met"
    assert mt.target_status(3, 2, 5, date(2026, 9, 1), today) == "on_track"
    assert mt.target_status(3, 1, 5, date(2026, 9, 1), today) == "behind"
    assert mt.target_status(3, 1, 5, date(2026, 5, 1), today) == "overdue"


def test_nfr_mod_06_readiness_bands_are_validated():
    assert SkillsConfig(ready_now=80, ready_soon=60).ready_soon == 60
    with pytest.raises(ValidationError):
        SkillsConfig(ready_now=70, ready_soon=70)
