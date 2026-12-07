"""The attrition model as pure functions (FR-ANL-16, FR-ANL-18, AD-20).

Like ``dashboard/kpis.py`` and ``planning/forecast.py``, nothing here reads the database.

The model is a *discrete-time survival model*: a logistic regression on person-months. Each row is
one person in one month, described by the features the person had on the first day of that month;
the label is 1 when the person left voluntarily during that month. The fitted probability is the
monthly *hazard* h; the risk of leaving within H months, with the features unchanged, is
1 − (1 − h)^H. Using every person-month (instead of one row per person) lets a company with a
few hundred people and one year of data learn from all of it, and people who joined or left in
the middle of the period are counted correctly.

Fitting: Newton–Raphson (iteratively reweighted least squares) on standardized features, with an
L2 penalty on the coefficients (not on the intercept). The penalty keeps the model stable with few
exits and makes coefficients comparable: on standardized features, a larger |coefficient| means
a stronger factor. Every prediction splits into one additive contribution per feature
(coefficient × standardized value) on the log-odds scale, which is how a risk is explained.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from math import exp, log, sqrt


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1 / (1 + exp(-z))
    e = exp(z)
    return e / (1 + e)


def within(hazard: float, months: int) -> float:
    """Probability of at least one event in ``months`` months at a constant monthly hazard."""
    return 1 - (1 - hazard) ** months


# ---------- Standardization ----------

CLIP = 3.0  # standardized values are limited to ± 3 standard deviations (winsorizing)


@dataclass(frozen=True)
class Scaler:
    """Mean and standard deviation of every feature in the training data. A missing value (None)
    becomes the mean, i.e. a standardized 0: it neither raises nor lowers the risk. An extreme value
    counts as 3 standard deviations, so one unusual number cannot dominate a prediction."""

    means: tuple[float, ...]
    stds: tuple[float, ...]

    def transform(self, row: Sequence[float | None]) -> list[float]:
        return [0.0 if v is None else max(-CLIP, min(CLIP, (v - m) / s)) for v, m, s in zip(row, self.means, self.stds)]


def fit_scaler(rows: Sequence[Sequence[float | None]]) -> Scaler:
    width = len(rows[0]) if rows else 0
    means, stds = [], []
    for j in range(width):
        values = [r[j] for r in rows if r[j] is not None]
        mean = sum(values) / len(values) if values else 0.0
        var = sum((v - mean) ** 2 for v in values) / len(values) if values else 0.0
        means.append(mean)
        stds.append(sqrt(var) if var > 1e-12 else 1.0)  # a constant feature stays 0 after scaling
    return Scaler(tuple(means), tuple(stds))


# ---------- Logistic regression ----------

@dataclass(frozen=True)
class Logistic:
    intercept: float
    coefs: tuple[float, ...]

    def log_odds(self, z: Sequence[float]) -> float:
        return self.intercept + sum(b * x for b, x in zip(self.coefs, z))

    def hazard(self, z: Sequence[float]) -> float:
        return sigmoid(self.log_odds(z))

    def contributions(self, z: Sequence[float]) -> list[float]:
        """How much each feature moves the log-odds away from an average person."""
        return [b * x for b, x in zip(self.coefs, z)]


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve a·x = b by Gaussian elimination with partial pivoting (a is small and positive definite)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise ValueError("singular system")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            if f:
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def fit_logistic(z_rows: Sequence[Sequence[float]], labels: Sequence[int], l2: float = 1.0,
                 iterations: int = 30, tol: float = 1e-7, start: Logistic | None = None) -> Logistic:
    """Maximum-likelihood logistic regression with an L2 penalty, by Newton–Raphson.

    ``z_rows`` are standardized features. ``start`` (e.g. the full model before a cross-validation
    fold) makes the fit converge in a few steps.
    """
    if not z_rows:
        raise ValueError("no training rows")
    p = len(z_rows[0]) + 1
    if start is not None:
        beta = [start.intercept, *start.coefs]
    else:
        rate = min(max(sum(labels) / len(labels), 1e-4), 1 - 1e-4)
        beta = [_logit(rate)] + [0.0] * (p - 1)
    rows = [(1.0, *z) for z in z_rows]
    for _ in range(iterations):
        grad = [0.0] * p
        hess = [[0.0] * p for _ in range(p)]
        for x, y in zip(rows, labels):
            mu = sigmoid(sum(b * v for b, v in zip(beta, x)))
            w, r = mu * (1 - mu), y - mu
            for j in range(p):
                xj = x[j]
                grad[j] += r * xj
                wx = w * xj
                row = hess[j]
                for k in range(j, p):
                    row[k] += wx * x[k]
        for j in range(p):
            for k in range(j):
                hess[j][k] = hess[k][j]
        for j in range(1, p):  # the penalty: −l2/2 × Σ b²
            grad[j] -= l2 * beta[j]
            hess[j][j] += l2
        step = _solve(hess, grad)
        beta = [b + s for b, s in zip(beta, step)]
        if max(abs(s) for s in step) < tol:
            break
    return Logistic(beta[0], tuple(beta[1:]))


def _logit(p: float) -> float:
    return log(p / (1 - p))


# ---------- Measuring a model ----------

def auc(scores: Sequence[float], labels: Sequence[int]) -> float | None:
    """Area under the ROC curve: the probability that a random leaver was ranked above a random
    stayer (0.5 = guessing, 1 = perfect). Ties count half. None without both classes."""
    pairs = sorted(zip(scores, labels))
    positives = sum(labels)
    negatives = len(labels) - positives
    if not positives or not negatives:
        return None
    rank_sum, i = 0.0, 0
    while i < len(pairs):  # average ranks over ties
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        average_rank = (i + 1 + j) / 2
        rank_sum += average_rank * sum(label for _, label in pairs[i:j])
        i = j
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


def captured(scores: Sequence[float], labels: Sequence[int], share: float = 0.2) -> int:
    """How many of the events fall into the ``share`` of rows with the highest scores."""
    if not scores:
        return 0
    top = max(1, round(len(scores) * share))
    ranked = sorted(zip(scores, labels), key=lambda x: -x[0])[:top]
    return sum(label for _, label in ranked)


def calibration(scores: Sequence[float], labels: Sequence[int], bins: int = 5) -> list[tuple[float, int, int]]:
    """(predicted events, actual events, rows) for each of ``bins`` equal groups, lowest scores first."""
    ranked = sorted(zip(scores, labels))
    n = len(ranked)
    out = []
    for b in range(bins):
        part = ranked[b * n // bins:(b + 1) * n // bins]
        out.append((sum(s for s, _ in part), sum(label for _, label in part), len(part)))
    return out


def level(probability: float, medium: float, high: float) -> str:
    return "high" if probability >= high else "medium" if probability >= medium else "low"
