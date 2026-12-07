"""The attrition prediction pipeline (feature 3.2.3, FR-ANL-15…17, AD-20, pipe-and-filter style).

A model run is a batch job made of filters; each filter takes the output of the one before:

    extract → anonymize → facts → person-months → train → validate → score

- *extract* reads the history through the bulk service functions of Core HR and talent (AD-3, AD-15);
  it is the only filter that touches the database, and it only reads.
- *anonymize* turns employees into pseudonymous subjects and drops what the model must not see:
  names, birth dates (age), reasons as text and managers (AD-21). Only the scoring step maps a
  pseudonym back to the employee, and only for people employed today.
- *facts* reduces attendance, leave, payroll, career moves, ratings and exits to monthly numbers.
- *person-months* builds the training table: one row per person and month with the features of
  the first day of the month and whether the person left voluntarily in that month.
- *train* fits the logistic regression of ``model.py``; *validate* measures it by cross-validation
  grouped by person, against a department-rate baseline, and with a backtest on the last months
  that the model never saw; *score* predicts every current employee's risk and its reasons.

``run`` returns plain data; the service stores it in one transaction (AD-20).
"""

import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app.analytics.attrition import features as ft
from app.analytics.attrition import model as ml
from app.analytics.dashboard import kpis
from app.config import Settings
from app.core_hr.attendance import service as attendance
from app.core_hr.employees import service as employees
from app.core_hr.leave import service as leave
from app.core_hr.payroll import service as payroll
from app.errors import ValidationFailed
from app.talent.performance import service as performance


class NotEnoughHistory(ValidationFailed):
    pass


@dataclass
class Extract:
    records: list               # employees.WorkforceRecord
    totals: list                # attendance.AttendanceTotals
    leave: list                 # leave.LeavePeriod
    payslips: list              # payroll.PayslipCost
    moves: dict[int, list[date]]
    ratings: list               # performance.RatingFact


@dataclass
class Score:
    employee_id: int
    department_id: int
    probability: float
    level: str
    values: list[float | None]
    contributions: list[float]


@dataclass
class Result:
    as_of: date
    training_months: list
    horizon: int
    rows: int
    exits: int
    people: int
    scaler: ml.Scaler
    model: ml.Logistic
    base_rate: float
    auc: float | None
    baseline_auc: float | None
    top_share: float | None
    calibration: list[dict]
    holdout: dict | None
    scores: list[Score]
    known_leavers: int
    duration: float = 0.0
    notes: list[str] = field(default_factory=list)


# ---------- Filters ----------

def extract(db: Session, settings: Settings, as_of: date, months: list) -> Extract:
    """Read the history up to ``as_of`` (only reads; nothing is copied into analytics tables)."""
    lookback = settings.analytics.attrition.lookback_months
    first = kpis.bounds(ft.months_before(ft.first_of(months[0]), lookback)[0])[0]
    last_day = kpis.bounds(months[-1])[1]
    return Extract(
        records=employees.workforce(db, first, as_of),
        totals=attendance.monthly_totals(db, settings, first, last_day),
        leave=leave.approved_between(db, first, last_day),
        payslips=payroll.approved_costs(db, (first.year, first.month), months[-1]),
        moves=employees.career_moves(db),
        ratings=performance.rating_history(db),
    )


def anonymize(records, involuntary: set[str], as_of: date) -> tuple[list[ft.Subject], dict[int, int]]:
    """Pseudonymous subjects in a shuffled order, and the pseudonym → employee map kept for scoring.

    Exits after ``as_of`` are still in the future for this run: the person counts as employed. A run for
    today knows the resignations already recorded (those people are not scored); a run for a past day
    cannot know when a resignation was recorded, so it treats every later exit as unknown.
    """
    current = as_of >= date.today()
    order = list(records)
    random.Random(len(order)).shuffle(order)  # keys do not reveal the employee number order
    subjects, identity = [], {}
    for key, r in enumerate(order):
        left = r.termination_date if r.termination_date and r.termination_date <= as_of else None
        voluntary = None if left is None else (r.termination_reason or "").strip() not in involuntary
        subjects.append(ft.Subject(key=key, department_id=r.department_id, position_id=r.position_id,
                                   hire_date=r.hire_date, termination_date=left, voluntary=voluntary,
                                   leaving=current and left is None and r.termination_date is not None))
        identity[key] = r.id
    return subjects, identity


def facts(data: Extract, subjects: list[ft.Subject], identity: dict[int, int], settings: Settings,
          days: list[date]) -> ft.Facts:
    key_of = {employee_id: key for key, employee_id in identity.items()}
    by_key = {s.key: s for s in subjects}
    out = ft.Facts()
    for t in data.totals:
        key = key_of.get(t.employee_id)
        out.tracked.add((t.year, t.month))
        if key is not None:
            out.overtime.setdefault(key, {})[(t.year, t.month)] = t.overtime_hours
    present = {(key_of.get(t.employee_id), t.year, t.month): t.days_present for t in data.totals}
    leave_by = defaultdict(list)
    for item in data.leave:
        if item.employee_id in key_of:
            leave_by[key_of[item.employee_id]].append(item)
    if out.tracked:
        months = sorted(out.tracked)
        workdays = kpis.Workdays(kpis.bounds(months[0])[0], kpis.bounds(months[-1])[1])
        codes = set(settings.analytics.absence_leave_codes)
        for s in subjects:
            for m in months:
                span = kpis.employed_days(s.hire_date, s.termination_date, m)
                if span is None:
                    continue
                v = kpis.absence(workdays, span, leave_by.get(s.key, []), codes, present.get((s.key, *m), 0), True)
                out.absence.setdefault(s.key, {})[m] = v["absence_leave"] + v["unexcused"]
    base = [(key_of[c.employee_id], (c.year, c.month),
             float(c.gross) - float(c.overtime_pay) - float(c.bonuses) - float(c.benefits))
            for c in data.payslips if c.employee_id in key_of]
    out.pay_ratio = ft.peer_ratios(base, {k: s.position_id for k, s in by_key.items()},
                                   {k: s.department_id for k, s in by_key.items()})
    out.moves = {key_of[e]: days_ for e, days_ in data.moves.items() if e in key_of}
    for r in sorted(data.ratings, key=lambda x: x.known_from):
        if r.employee_id in key_of:
            out.ratings.setdefault(key_of[r.employee_id], []).append((r.known_from, r.rating))
    out.team_exits = ft.team_exit_shares(subjects, days)
    return out


def person_months(subjects: list[ft.Subject], months: list, facts_: ft.Facts, lookback: int):
    """Training rows: (subject key, month index, features, left voluntarily in the month).

    A person is at risk in a month when employed on its first day; a month in which the company
    ended the employment is left out (it is neither a stay nor a voluntary exit).
    """
    rows = []
    for i, m in enumerate(months):
        first, last = kpis.bounds(m)
        for s in subjects:
            if not s.employed_on(first - _DAY) or s.hire_date >= first:
                continue
            left = s.termination_date is not None and first <= s.termination_date <= last
            if left and not s.voluntary:
                continue
            rows.append((s.key, i, ft.vector(s, first, facts_, lookback), int(left)))
    return rows


def _fit(rows, l2: float, start: ml.Logistic | None = None) -> tuple[ml.Scaler, ml.Logistic]:
    scaler = ml.fit_scaler([r[2] for r in rows])
    return scaler, ml.fit_logistic([scaler.transform(r[2]) for r in rows], [r[3] for r in rows], l2, start=start)


def _department_rates(rows, subjects_by_key) -> tuple[dict[int, float], float]:
    """Monthly voluntary exit rate per department (the baseline: what the planning forecast uses)."""
    exits, total = defaultdict(int), defaultdict(int)
    for key, _i, _x, y in rows:
        dep = subjects_by_key[key].department_id
        exits[dep] += y
        total[dep] += 1
    overall = sum(exits.values()) / max(1, sum(total.values()))
    prior = 60  # person-months of the company rate, as in the planning forecast
    return {d: (exits[d] + prior * overall) / (total[d] + prior) for d in total}, overall


def validate(rows, subjects: list[ft.Subject], facts_: ft.Facts, months: list, cfg, full: ml.Logistic) -> dict:
    """Cross-validation grouped by person, a department-rate baseline and a backtest on the last months."""
    by_key = {s.key: s for s in subjects}
    folds = cfg.folds
    predicted, baseline, labels = [], [], []
    for f in range(folds):
        train = [r for r in rows if r[0] % folds != f]
        test = [r for r in rows if r[0] % folds == f]
        if not test or not sum(r[3] for r in train):
            continue
        scaler, fitted = _fit(train, cfg.regularization, start=full)
        rates, overall = _department_rates(train, by_key)
        for key, _i, x, y in test:
            predicted.append(fitted.hazard(scaler.transform(x)))
            baseline.append(rates.get(by_key[key].department_id, overall))
            labels.append(y)
    bins = ml.calibration(predicted, labels) if predicted else []
    names = ["Lowest 20 %", "20–40 %", "40–60 %", "60–80 %", "Highest 20 %"]
    out = {
        "auc": _round(ml.auc(predicted, labels), 3), "baseline_auc": _round(ml.auc(baseline, labels), 3),
        "top_share": (round(100 * ml.captured(predicted, labels) / sum(labels), 1) if sum(labels) else None),
        "calibration": [{"label": names[i] if len(bins) == 5 else str(i + 1), "predicted": round(p, 1),
                         "actual": a, "rows": n} for i, (p, a, n) in enumerate(bins)],
        "holdout": None,
    }

    # Backtest: a model trained without the last ``holdout_months`` months predicts who leaves in them.
    h = cfg.holdout_months
    if len(months) > h + 3:
        train = [r for r in rows if r[1] < len(months) - h]
        start = ft.first_of(months[-h])
        end = kpis.bounds(months[-1])[1]
        if sum(r[3] for r in train) >= 3:
            scaler, fitted = _fit(train, cfg.regularization, start=full)
            rates, overall = _department_rates(train, by_key)
            scores, base, actual = [], [], []
            for s in subjects:
                if not s.employed_on(start - _DAY) or s.hire_date >= start:
                    continue
                left = s.termination_date is not None and start <= s.termination_date <= end
                if left and not s.voluntary:
                    continue
                hazard = fitted.hazard(scaler.transform(ft.vector(s, start, facts_, cfg.lookback_months)))
                scores.append(ml.within(hazard, h))
                base.append(ml.within(rates.get(s.department_id, overall), h))
                actual.append(int(left))
            exits = sum(actual)
            out["holdout"] = {
                "period": f"{kpis.label(months[-h])} – {kpis.label(months[-1])}", "people": len(actual),
                "exits": exits, "predicted": round(sum(scores), 1), "auc": _round(ml.auc(scores, actual), 3),
                "baseline_auc": _round(ml.auc(base, actual), 3), "captured": ml.captured(scores, actual),
                "top_share": round(100 * ml.captured(scores, actual) / exits, 1) if exits else None,
            }
    return out


def score(subjects: list[ft.Subject], identity: dict[int, int], as_of: date, facts_: ft.Facts, cfg,
          scaler: ml.Scaler, fitted: ml.Logistic) -> list[Score]:
    """Risk of everyone employed on ``as_of`` whose exit is not known yet (people under notice are not scored)."""
    day = ft.first_of((as_of.year, as_of.month))
    out = []
    for s in subjects:
        if not s.employed_on(as_of) or s.leaving:
            continue
        x = ft.vector(s, max(day, s.hire_date), facts_, cfg.lookback_months)
        z = scaler.transform(x)
        probability = ml.within(fitted.hazard(z), cfg.horizon_months)
        out.append(Score(employee_id=identity[s.key], department_id=s.department_id,
                         probability=round(probability, 4),
                         level=ml.level(probability, cfg.medium_risk, cfg.high_risk),
                         values=[None if v is None else round(v, 2) for v in x],
                         contributions=[round(c, 3) for c in fitted.contributions(z)]))
    return out


_DAY = date(2000, 1, 2) - date(2000, 1, 1)


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


# ---------- The job ----------

def run(db: Session, settings: Settings, as_of: date | None = None) -> Result:
    started = time.perf_counter()
    cfg = settings.analytics.attrition
    as_of = as_of or date.today()
    months = kpis.last_months(as_of, cfg.training_months)

    data = extract(db, settings, as_of, months)
    involuntary = {r.strip() for r in cfg.involuntary_reasons}
    subjects, identity = anonymize(data.records, involuntary, as_of)
    days = [ft.first_of(m) for m in months] + [ft.first_of((as_of.year, as_of.month))]
    facts_ = facts(data, subjects, identity, settings, days)
    rows = person_months(subjects, months, facts_, cfg.lookback_months)

    exits = sum(r[3] for r in rows)
    if exits < cfg.min_exits:
        raise NotEnoughHistory(f"Not enough history to learn from: {exits} voluntary exits in "
                               f"{kpis.label(months[0])} – {kpis.label(months[-1])}, at least {cfg.min_exits} needed")
    scaler, fitted = _fit(rows, cfg.regularization)
    checks = validate(rows, subjects, facts_, months, cfg, fitted)
    scores = score(subjects, identity, as_of, facts_, cfg, scaler, fitted)
    known = sum(1 for s in subjects if s.leaving)
    notes = []
    if checks["auc"] is not None and checks["baseline_auc"] is not None and checks["auc"] <= checks["baseline_auc"]:
        notes.append("The model ranks no better than the department exit rates; use it with care.")
    return Result(
        as_of=as_of, training_months=months, horizon=cfg.horizon_months, rows=len(rows), exits=exits,
        people=len({r[0] for r in rows}), scaler=scaler, model=fitted, base_rate=exits / len(rows),
        auc=checks["auc"], baseline_auc=checks["baseline_auc"], top_share=checks["top_share"],
        calibration=checks["calibration"], holdout=checks["holdout"], scores=scores, known_leavers=known,
        duration=round(time.perf_counter() - started, 2), notes=notes,
    )
