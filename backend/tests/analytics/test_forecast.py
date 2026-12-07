"""The workforce forecasting models as pure functions (FR-ANL-10…14, AD-18)."""

from datetime import date

import pytest

from app.analytics.planning import forecast as fc


def test_fr_anl_10_forecast_months_start_with_the_current_month():
    assert fc.next_months(date(2026, 11, 20), 3) == [(2026, 11), (2026, 12), (2027, 1)]
    assert fc.interval_share(1.28) == 80.0 and fc.interval_share(1.96) == 95.0


def test_fr_anl_10_supply_is_a_stock_flow_with_attrition_signed_hires_and_known_exits():
    # 100 people, 1 % leave every month, two people start in month 2, one known leaver in month 3.
    headcount, exits, new = fc.project(100, 0.01, [0, 2, 0], [0, 0, 1])
    assert headcount == pytest.approx([99, 100.01, 98.0099])
    assert exits == pytest.approx([1, 0.99, 2.0001])
    assert new == [0, 0, 0]  # without a demand nobody new is hired
    low, high = fc.ranges(headcount, exits, z=1.28)
    assert low[0] == pytest.approx(99 - 1.28) and high[0] == pytest.approx(99 + 1.28)
    assert high[2] - low[2] == pytest.approx(2 * 1.28 * (1 + 0.99 + 2.0001) ** 0.5)  # grows with cumulative exits


def test_fr_anl_10_small_groups_lean_on_the_company_attrition_rate():
    company = 0.01
    assert fc.shrunk_rate(0, 0, company, 60) == company                        # no history: the company rate
    assert fc.shrunk_rate(1, 36, company, 60) == pytest.approx((1 + 0.6) / 96)  # 3 people, one exit
    assert fc.shrunk_rate(60, 6000, company, 60) == pytest.approx(0.01)        # large groups keep their own rate
    assert fc.shrunk_rate(1, 36, company, 0) == pytest.approx(1 / 36)
    assert fc.annual_percent(0.01) == 11.4 and fc.annual_percent(None) is None
    assert fc.monthly_rate(3, 300) == 0.01 and fc.monthly_rate(3, 0) is None


def test_fr_anl_11_demand_grows_with_revenue_and_shrinks_with_productivity():
    ratio = fc.growth_ratio(10, 0)
    assert ratio == pytest.approx(1.1)
    # The average of the last 12 months describes their middle, 6.5 months before the current month.
    assert fc.required(100, ratio, 11, 12) == pytest.approx(100 * 1.1 ** (17.5 / 12))
    assert fc.required(100, fc.growth_ratio(10, 10), 11, 12) == pytest.approx(100)  # productivity absorbs growth
    assert fc.towards(10, 13, 3) == [11, 12, 13]  # a straight line to the target


def test_fr_anl_12_the_plan_hires_what_the_supply_misses():
    headcount, exits, new = fc.project(10, 0.1, [0, 0, 0], [0, 0, 0], demand=[10, 11, 11])
    assert new == pytest.approx([1, 2, 1.1])  # 10 → 9 after exits, 2 to reach 11; then 9.9 → 11
    assert headcount == pytest.approx([10, 11, 11])
    # Above the demand nobody is let go: the headcount only falls through attrition.
    headcount, _exits, new = fc.project(10, 0.1, [0, 0], [0, 0], demand=[5, 5])
    assert headcount == pytest.approx([9, 8.1]) and new == [0, 0]
    assert fc.first_need([0.2, 0.2, 0.2, 2]) == 2           # half a person by the third month
    assert fc.first_need([0.5, 1, 1], threshold=2.5) == 2  # after two open seats
    assert fc.first_need([0, 0.1]) is None
    assert fc.pace_gap(2, 1, 1.5) and not fc.pace_gap(1.4, 1, 1.5) and not fc.pace_gap(0.4, 0, 1.5)


def test_fr_anl_14_revenue_keeps_its_season_and_raises_compound_from_their_month():
    history = [(2026, m) for m in range(1, 13)]
    revenue = {(2026, m): (120 if m == 12 else 100) for m in range(1, 12)} | {(2026, 12): 120}
    future = [(2027, 1), (2027, 2), (2027, 12)]  # the k-th forecast month grows for k + 6.5 months
    expected = [100 * 1.1 ** (6.5 / 12), 100 * 1.1 ** (7.5 / 12), 120 * 1.1 ** (8.5 / 12)]
    assert fc.revenue_forecast(revenue, history, future, 10) == pytest.approx(expected)
    assert fc.revenue_forecast({}, history, future, 10) == [None, None, None]
    assert fc.change_percent([110, 110], [100]) == 10.0 and fc.change_percent([], [1]) is None
    assert fc.raise_factors([(2026, 12), (2027, 1), (2027, 6), (2028, 1)], 1, 10) == pytest.approx([1, 1.1, 1.1, 1.21])
    assert fc.monthly_cost(10, 50_000, 5_000, 1.1) == pytest.approx(605_000)
