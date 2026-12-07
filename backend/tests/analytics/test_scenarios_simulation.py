"""The scenario simulation as pure functions (FR-ANL-28, FR-ANL-29, AD-24).

Every rule is checked with one or two hand-made departments, so the numbers can be followed by hand:
pay of 10,000 a head and month, a full-time month of 160 hours, revenue of 20,000 a person and month.
"""

from datetime import date

import pytest

from app.analytics.planning import forecast as fc
from app.analytics.scenarios import simulation as sim

FUTURE = fc.next_months(date(2027, 1, 15), 12)


def unit(id=1, current=10, rate=0.0, overtime=0.0, target=None, base_cost=10_000.0):
    return sim.Unit(id=id, current=current, rate=rate, joining=[0] * 12, leaving=[0] * 12, average=current,
                    target=target if target is not None else current, base_cost=base_cost, bonus={},
                    overtime=overtime, planned_seats=current)


def world(**changes):
    values = dict(future=FUTURE, history_length=12, revenue_growth_pct=0, productivity_change_pct=0,
                  salary_increase_pct=0, salary_increase_month=1, revenue=[2_000_000.0] * 12,
                  revenue_per_employee=20_000.0, fte_hours=160.0, voluntary_share=1.0, lead_months=0.0,
                  overtime_multiplier=1.5, hiring_cost_months=3.0, severance_months=3.0, absorption=0.5,
                  unfilled_share=0.5)
    values.update(changes)
    return sim.World(**values)


def project(units, levers, w=None, effects=None):
    w = w or world()
    baseline = sim.run(units, w, [])
    return baseline, sim.run(units, w, levers, effects, baseline)


def test_fr_anl_28_month_index_counts_from_the_first_forecast_month():
    assert FUTURE[0] == (2027, 1)
    assert [sim.month_index(FUTURE, m) for m in ("2027-01", "2027-03", "2026-12", "2028-01")] == [0, 2, -1, 12]


def test_fr_anl_28_without_changes_the_scenario_is_the_plan():
    units = [unit(rate=0.02, overtime=40), unit(id=2, current=5, target=7)]
    baseline, scenario = project(units, [])
    assert scenario.units[2].headcount == baseline.units[2].headcount
    assert baseline.units[2].headcount[-1] == pytest.approx(7)  # the plan hires up to the target
    assert scenario.net_against(baseline) == pytest.approx(0)
    assert sum(scenario.total.overtime_pay) == pytest.approx(0)


def test_fr_anl_28_hires_add_capacity_relieve_overtime_and_cost_hiring():
    units = [unit(overtime=200)]  # 200 h of overtime a month: more than one full-time person
    baseline, scenario = project(units, [sim.Lever("hire", [1], t0=2, people=2)])
    path = scenario.units[1]
    assert path.headcount[1] == pytest.approx(10) and path.headcount[2] == pytest.approx(12)
    assert path.hires[2] == pytest.approx(2)
    assert path.one_off["hiring"][2] == pytest.approx(2 * 3 * 10_000)        # 3 months of pay a hire
    # Two more people than the work needs absorb 0.5 × 2 × 160 = 160 h of the 200 h overtime.
    assert path.overtime[2] == pytest.approx(40)
    assert path.overtime_pay[2] == pytest.approx(-160 * 10_000 / 160 * 1.5)  # overtime pay saved
    assert path.pay[2] - baseline.units[1].pay[2] == pytest.approx(2 * 10_000)
    assert sum(scenario.revenue_at_risk) == pytest.approx(0)


def test_fr_anl_28_reduction_by_attrition_is_slow_and_free_layoffs_cost_severance():
    units = [unit(rate=0.05)]
    _base, slow = project(units, [sim.Lever("reduce", [1], t0=0, people=2, mode="attrition")])
    _base, fast = project(units, [sim.Lever("reduce", [1], t0=0, people=2, mode="layoff")])
    assert slow.units[1].layoffs[0] == 0 and sum(slow.units[1].one_off["severance"]) == 0
    assert slow.units[1].headcount[0] == pytest.approx(9.5)   # leavers are not replaced …
    assert slow.units[1].headcount[-1] == pytest.approx(8)    # … until the smaller team is reached
    assert fast.units[1].layoffs[0] == pytest.approx(2) and fast.units[1].headcount[0] == pytest.approx(8)
    assert sum(fast.units[1].one_off["severance"]) == pytest.approx(2 * 3 * 10_000)
    assert sum(slow.revenue_at_risk) == pytest.approx(sum(_base.revenue_at_risk))  # the work went with them


def test_fr_anl_28_a_freeze_leaves_work_undone_raises_overtime_and_puts_revenue_at_risk():
    units = [unit(rate=0.1)]
    baseline, frozen = project(units, [sim.Lever("freeze", [1], t0=0, t1=3)])
    path = frozen.units[1]
    assert path.hires[:3] == [0, 0, 0] and path.headcount[2] == pytest.approx(10 * 0.9 ** 3)
    assert path.headcount[3] == pytest.approx(10)  # hiring resumes after the freeze
    missing = 10 - 10 * 0.9 ** 3
    assert path.shortfall[2] == pytest.approx(missing)
    assert frozen.revenue_at_risk[2] == pytest.approx(missing * 20_000 * 0.5)
    assert path.overtime[2] == pytest.approx(0.5 * missing * 160)  # the rest of the team absorbs half
    assert frozen.net_against(baseline) < 0


def test_fr_anl_28_a_merge_moves_people_work_and_their_pay():
    units = [unit(id=1, current=4, base_cost=8_000), unit(id=2, current=10)]
    baseline, merged = project(units, [sim.Lever("transfer", [1], t0=1, target=2)])
    assert merged.units[1].headcount[1] == 0 and merged.units[2].headcount[1] == pytest.approx(14)
    assert merged.units[2].work[1] == pytest.approx(14)
    assert merged.units[2].pay[1] == pytest.approx(14 * 10_000 - 4 * 2_000)  # they keep their own pay
    assert sum(merged.total.cost()) == pytest.approx(sum(baseline.total.cost()))


def test_fr_anl_28_raises_bonuses_retention_programmes_and_trainings():
    units = [unit(rate=0.02)]
    w = world()
    baseline = sim.run(units, w, [])
    levers = [sim.Lever("raise", [1], t0=6, percent=10), sim.Lever("bonus", [1], t0=3, amount=5_000),
              sim.Lever("retention", [1], t0=0, percent=-50, amount=1_000),
              sim.Lever("training", [1], t0=2, people=4, amount=2_500)]
    s = sim.run(units, w, levers, None, baseline)
    assert s.units[1].pay[5] == pytest.approx(baseline.units[1].pay[5])
    assert s.units[1].pay[6] == pytest.approx(1.1 * baseline.units[1].pay[6])
    assert s.units[1].one_off["bonus"][3] == pytest.approx(10 * 5_000)
    assert s.units[1].exits[0] == pytest.approx(10 * 0.01)  # half the exits
    assert sum(s.total.one_off["programme"]) == pytest.approx(12 * 1_000)
    assert s.total.one_off["training"][2] == pytest.approx(4 * 2_500)


def test_fr_anl_29_behavioural_effects_scale_only_the_voluntary_exits():
    rows = [(1, [2.0]), (2, [4.0])]
    risk = lambda values: values[0] / 10  # noqa: E731
    assert sim.group_factor(risk, rows, lambda _k, v: [v[0] / 2]) == pytest.approx(0.5)
    assert sim.rate_factor(0.5, voluntary_share=0.8) == pytest.approx(0.6)
    assert sim.rate_factor(0.5, voluntary_share=0.8, strength=0.5) == pytest.approx(0.8)
    units = [unit(rate=0.02)]
    _b, s = project(units, [], effects={1: (6, 0.5)})
    assert s.units[1].exits[5] == pytest.approx(10 * 0.02) and s.units[1].exits[6] == pytest.approx(10 * 0.01)


def test_fr_anl_29_net_impact_adds_cost_and_revenue_at_risk():
    units = [unit(rate=0.1)]
    baseline, scenario = project(units, [sim.Lever("freeze", [1], t0=0, t1=2)])
    expected = (baseline.total_cost() + sum(baseline.revenue_at_risk)) - (scenario.total_cost()
                                                                           + sum(scenario.revenue_at_risk))
    assert scenario.net_against(baseline) == pytest.approx(expected)
    assert scenario.total.one_off["hiring"][2] > baseline.total.one_off["hiring"][2]  # catching up costs hiring
