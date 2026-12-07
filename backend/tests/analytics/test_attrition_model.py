"""The attrition model and its features as pure functions (FR-ANL-15, FR-ANL-16, AD-20, AD-21)."""

import random
from datetime import date, timedelta

import pytest

from app.analytics.attrition import features as ft
from app.analytics.attrition import model as ml
from app.analytics.attrition import pipeline
from app.analytics.dashboard import kpis


def test_logistic_regression_recovers_the_coefficients_it_was_generated_with():
    rng = random.Random(7)
    rows, labels = [], []
    for _ in range(6000):
        x = [rng.gauss(0, 1), rng.gauss(0, 1)]
        rows.append(x)
        labels.append(int(rng.random() < ml.sigmoid(-2 + 1.0 * x[0] - 0.5 * x[1])))
    fitted = ml.fit_logistic(rows, labels, l2=0)
    assert fitted.intercept == pytest.approx(-2, abs=0.15)
    assert fitted.coefs[0] == pytest.approx(1.0, abs=0.12) and fitted.coefs[1] == pytest.approx(-0.5, abs=0.12)
    shrunk = ml.fit_logistic(rows, labels, l2=2000)  # the penalty pulls coefficients toward 0, never the intercept
    assert abs(shrunk.coefs[0]) < abs(fitted.coefs[0]) / 2
    contributions = fitted.contributions([1.0, 2.0])
    assert contributions == pytest.approx([fitted.coefs[0], 2 * fitted.coefs[1]])
    assert fitted.log_odds([1.0, 2.0]) == pytest.approx(fitted.intercept + sum(contributions))


def test_scaler_imputes_missing_values_as_average_and_limits_extremes():
    scaler = ml.fit_scaler([[1.0, None], [3.0, 5.0], [5.0, 5.0]])
    assert scaler.means == (3.0, 5.0) and scaler.stds[1] == 1.0  # a constant column is not divided by 0
    assert scaler.transform([3.0, None]) == [0.0, 0.0]
    assert scaler.transform([1000.0, 5.0])[0] == ml.CLIP


def test_auc_capture_calibration_and_horizon():
    assert ml.auc([0.9, 0.8, 0.2, 0.1], [1, 1, 0, 0]) == 1.0
    assert ml.auc([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]) == 0.0
    assert ml.auc([0.5, 0.5, 0.5, 0.5], [1, 0, 1, 0]) == 0.5
    assert ml.auc([0.5, 0.4], [0, 0]) is None
    assert ml.captured([0.9, 0.1, 0.8, 0.2, 0.3], [1, 0, 0, 1, 0], share=0.4) == 1
    assert ml.calibration([0.1, 0.2, 0.3, 0.4], [0, 0, 1, 1], bins=2) == [(pytest.approx(0.3), 0, 2),
                                                                         (pytest.approx(0.7), 2, 2)]
    assert ml.within(0.01, 12) == pytest.approx(1 - 0.99 ** 12)
    assert (ml.level(0.4, 0.18, 0.35), ml.level(0.2, 0.18, 0.35), ml.level(0.1, 0.18, 0.35)) == ("high", "medium", "low")


def test_features_use_only_what_was_known_before_the_day():
    day = date(2026, 6, 1)
    s = ft.Subject(key=1, department_id=10, position_id=5, hire_date=date(2025, 9, 1), termination_date=None,
                   voluntary=None)
    facts = ft.Facts(tracked={(2026, 3), (2026, 4), (2026, 5)},
                     overtime={1: {(2026, 3): 10, (2026, 4): 20, (2026, 5): 30, (2026, 6): 99}},
                     absence={1: {(2026, 5): 3}}, pay_ratio={1: {(2026, 4): 0.9}},
                     moves={1: [date(2026, 1, 1), date(2026, 7, 1)]},
                     ratings={1: [(date(2026, 1, 20), 4), (date(2026, 7, 15), 2)]},
                     team_exits={(10, day): 12.5})
    values = dict(zip(ft.KEYS, ft.vector(s, day, facts, lookback=3)))
    assert values["first_year"] == 1.0 and values["tenure_years"] == pytest.approx(0.75, abs=0.01)
    assert values["overtime_hours"] == 20 and values["absence_days"] == 1  # June is not looked at
    assert values["pay_vs_peers"] == pytest.approx(-10)
    assert values["years_since_progress"] == pytest.approx(151 / 365.25)  # the July raise lies in the future
    assert values["rating"] == 4 and values["team_exits"] == 12.5
    later = dict(zip(ft.KEYS, ft.vector(s, date(2026, 8, 1), facts, lookback=3)))
    assert later["rating"] == 2 and later["overtime_hours"] == 30  # only May of May–July was tracked


def test_protected_attributes_never_reach_the_model():
    assert not {"age", "birth_date", "gender", "department_id", "name"} & set(ft.KEYS)
    record = type("R", (), dict(id=7, department_id=1, position_id=2, manager_id=3, hire_date=date(2024, 1, 1),
                                termination_date=date(2026, 3, 31), termination_reason="Dismissal",
                                birth_date=date(1990, 1, 1), status="terminated"))
    subjects, identity = pipeline.anonymize([record], {"Dismissal"}, date(2026, 6, 1))
    assert identity == {subjects[0].key: 7}
    assert not hasattr(subjects[0], "birth_date") and not hasattr(subjects[0], "manager_id")
    assert subjects[0].voluntary is False  # the company decided: never a "voluntary exit" label


def test_person_months_label_voluntary_exits_and_leave_out_dismissals():
    months = [(2026, 1), (2026, 2), (2026, 3)]
    quit_ = ft.Subject(1, 1, 1, date(2024, 1, 1), date(2026, 2, 10), True)
    fired = ft.Subject(2, 1, 1, date(2024, 1, 1), date(2026, 2, 10), False)
    stays = ft.Subject(3, 1, 1, date(2024, 1, 1), None, None)
    joins = ft.Subject(4, 1, 1, date(2026, 2, 15), None, None)
    rows = pipeline.person_months([quit_, fired, stays, joins], months, ft.Facts(), 3)
    got = sorted((key, kpis.label(months[i]), y) for key, i, _x, y in rows)
    assert got == [(1, "2026-01", 0), (1, "2026-02", 1), (2, "2026-01", 0), (3, "2026-01", 0), (3, "2026-02", 0),
                   (3, "2026-03", 0), (4, "2026-03", 0)]


def test_peer_ratio_falls_back_to_the_department_and_team_exits_are_shares():
    month = (2026, 5)
    payslips = [(1, month, 900.0), (2, month, 1000.0), (3, month, 1100.0), (4, month, 2000.0)]
    ratios = ft.peer_ratios(payslips, {1: 10, 2: 10, 3: 10, 4: 11}, {1: 1, 2: 1, 3: 1, 4: 1})
    assert ratios[1][month] == pytest.approx(0.9) and ratios[4][month] == pytest.approx(2000 / 1050)
    day = date(2026, 6, 1)
    people = [ft.Subject(k, 1, 1, date(2024, 1, 1), None, None) for k in range(8)]
    people += [ft.Subject(8, 1, 1, date(2024, 1, 1), day - timedelta(days=30), True),
               ft.Subject(9, 1, 1, date(2024, 1, 1), day - timedelta(days=30), False)]
    assert ft.team_exit_shares(people, [day])[(1, day)] == pytest.approx(100 / 8)
