"""Offline monotone score calibration. No stored policy or implicit release threshold."""
from dataclasses import dataclass
from math import exp, isfinite, log, log1p


def _logit(score):
    if type(score) not in (float, int) or not 0 <= score <= 1:
        raise ValueError("invalid score")
    p = min(1-1e-9, max(score, 1e-9))
    return log(p) - log1p(-p)


def _sigmoid(x):
    return 1 / (1 + exp(-max(-50, min(x, 50))))


@dataclass(frozen=True)
class Platt:
    slope: float
    offset: float

    def __post_init__(self):
        if not (isfinite(self.slope) and self.slope > 0 and isfinite(self.offset)):
            raise ValueError("non-monotone calibration")

    def __call__(self, score):
        return _sigmoid(self.slope * _logit(score) + self.offset)


def fit_platt(observations):
    """Fit on (raw probability, binary target) pairs from training groups only."""
    data = [(_logit(p), y) for p, y in observations]
    if any(type(y) is not int for _, y in data) or {y for _, y in data} != {0, 1}:
        raise ValueError("need both binary labels")
    # Unit L2 penalty on slope, unpenalized intercept. Newton with line search.
    def loss(a, b):
        total = a*a/2
        for x, y in data:
            z = a*x + b
            total += max(0, z) - y*z + log1p(exp(-abs(z)))
        return total

    a, b = 0., 0.
    for _ in range(60):
        ga, gb = a, 0.
        aa, ab, bb = 1., 0., 0.
        for x, y in data:
            p = _sigmoid(a*x+b)
            w = p*(1-p)
            ga += (p-y)*x
            gb += p-y
            aa += w*x*x
            ab += w*x
            bb += w
        det = aa*bb - ab*ab
        if det <= 0:
            raise ValueError("singular calibration")
        da, db = (bb*ga-ab*gb)/det, (aa*gb-ab*ga)/det
        if max(abs(da), abs(db)) < 1e-8:
            return Platt(a, b)
        step = 1.
        previous = loss(a, b)
        while loss(a-step*da, b-step*db) > previous + 1e-11:
            step /= 2
            if step < 1e-10:
                raise ValueError("calibration step failed")
        a -= step*da
        b -= step*db
    raise ValueError("calibration did not converge")


def negative_cutoff(negatives, numerator=1, denominator=10):
    """Use score > cutoff. Ties on the training-set boundary stay in review."""
    scores = sorted(negatives, reverse=True)
    if (not scores or type(numerator) is not int or type(denominator) is not int
            or not 0 <= numerator < denominator):
        raise ValueError("invalid false-positive budget")
    for score in scores:
        _logit(score)
    return scores[len(scores)*numerator//denominator]
