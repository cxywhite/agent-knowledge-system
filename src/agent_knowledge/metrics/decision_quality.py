"""Offline classification metrics. Split calibration and evaluation by source first."""
import math
import sys


def _number(value):
    if type(value) not in (int, float) or not -sys.float_info.max <= value <= sys.float_info.max:
        raise ValueError("invalid_number")
    return float(value)


def _row(logits):
    if not isinstance(logits, (list, tuple)) or len(logits) < 2:
        raise ValueError("invalid_logits")
    return [_number(x) for x in logits]


def _batch(logits_rows, labels):
    if not isinstance(logits_rows, (list, tuple)) or not isinstance(labels, (list, tuple)):
        raise ValueError("invalid_batch")
    if len(logits_rows) != len(labels):
        raise ValueError("length_mismatch")
    rows = [_row(row) for row in logits_rows]
    for row, label in zip(rows, labels):
        if len(row) != len(rows[0]):
            raise ValueError("inconsistent_classes")
        if type(label) is not int or not 0 <= label < len(row):
            raise ValueError("invalid_label")
    return rows


def _temperature(value):
    value = _number(value)
    if value <= 0:
        raise ValueError("invalid_temperature")
    return value


def _gap(peak, value, temperature):
    gap = peak - value
    # Opposite finite extremes can overflow before the division.
    if math.isinf(gap):
        return peak / temperature - value / temperature
    return gap / temperature


def _distribution(row, temperature):
    winner = row.index(max(row))
    gaps = [_gap(row[winner], x, temperature) for x in row]
    weights = [math.exp(-gap) for gap in gaps]
    # Separate one unit weight so log1p preserves tiny losses for confident hits.
    rest = math.fsum(w for i, w in enumerate(weights) if i != winner)
    return [w / (1 + rest) for w in weights], winner, gaps, math.log1p(rest)


def probabilities(logits, temperature=1.0) -> list[float]:
    """Softmax of at least two finite logits at a positive finite temperature."""
    return _distribution(_row(logits), _temperature(temperature))[0]


def fit_temperature(logits_rows, labels) -> float:
    """Minimize calibration NLL. Flat logits keep T=1.

    Only pass the independent calibration split here. To handle optima at
    zero or infinity, use finite bounds spanning six orders of magnitude
    either side of both T=1 and the largest within-row logit range.
    """
    rows = _batch(logits_rows, labels)
    if not rows:
        raise ValueError("empty_calibration")
    scale = min(max(max(row) - min(row) for row in rows), sys.float_info.max)
    if not scale:
        return 1.0

    # NLL is convex in 1/T. Its derivative is E[logit] - true logit.
    # Divide every row's differences by the same scale to keep sums finite.
    differences = [[_gap(x, row[y], scale) for x in row] for row, y in zip(rows, labels)]

    def slope(t):
        return math.fsum(p * d for row, diff in zip(rows, differences)
                         for p, d in zip(_distribution(row, t)[0], diff))

    low = max(math.ulp(0.0), min(1.0, scale) * 1e-6)
    high = min(sys.float_info.max, max(1.0, scale) * 1e6)
    if slope(high) >= 0:
        return high
    if slope(low) <= 0:
        return low
    for _ in range(64):
        mid = math.sqrt(low) * math.sqrt(high)
        if not low < mid < high:
            break
        if slope(mid) > 0:
            low = mid
        else:
            high = mid
    return high


def evaluate(logits_rows, labels, *, temperature=1.0, target=0, threshold=0.8) -> dict:
    """Score held-out rows without fitting. Class ties favor the first index.

    Brier sums squared errors across classes, then averages over rows. NLL
    uses natural logs. Top-label ECE uses ten equal bins, left inclusive,
    with confidence 1 in the last bin. Answer iff P(target) >= threshold.
    Error rate is wrong / answered, miss rate is missed / positives.
    All means and rates with a zero denominator are None.
    """
    rows = _batch(logits_rows, labels)
    temperature = _temperature(temperature)
    threshold = _number(threshold)
    if not 0 <= threshold <= 1:
        raise ValueError("invalid_threshold")
    if type(target) is not int or target < 0 or (rows and target >= len(rows[0])):
        raise ValueError("invalid_target")

    n = len(rows)
    correct = positives = answered = wrong = missed = 0
    brier = nll = 0.0
    bins = [0.0] * 10
    for row, label in zip(rows, labels):
        probs, winner, gaps, log_sum = _distribution(row, temperature)
        hit = winner == label
        correct += hit
        brier += math.fsum((p - (i == label)) ** 2 for i, p in enumerate(probs))
        loss = (gaps[label] + log_sum) / n
        if math.isinf(loss):
            # Average first when a single gap is too large for a float.
            loss = _gap(row[winner] / n, row[label] / n, temperature)
        nll += loss
        confidence = probs[winner]
        bins[min(int(confidence * 10), 9)] += confidence - hit

        positive = label == target
        answer = probs[target] >= threshold
        positives += positive
        answered += answer
        wrong += answer and not positive
        missed += positive and not answer

    if not math.isfinite(nll):
        raise ValueError("nll_overflow")
    return {
        "samples": n, "correct": correct, "accuracy": correct / n if n else None,
        "brier": brier / n if n else None, "nll": nll if n else None,
        "ece": math.fsum(map(abs, bins)) / n if n else None,
        "temperature": temperature, "target": target, "threshold": threshold,
        "positives": positives, "answered": answered, "wrong": wrong, "missed": missed,
        "coverage": answered / n if n else None,
        "error_rate": wrong / answered if answered else None,
        "miss_rate": missed / positives if positives else None,
    }
