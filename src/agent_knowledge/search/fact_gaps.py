"""English lexical cues for choosing between two authorized evidence selections."""
from math import exp
import re


_WORD = re.compile(r"\d+(?:[.,]\d+)*|[A-Za-z]+")
_STOP = set("a an the is are was were in at and by to for it he she they this its of on from as with his her their who that be has had have".split())
_TIME = set("january february march april may june july august september october november december".split())
_SCOPE = set("not no never except only unless before after during until since between under over than without if while".split())


def _terms(sentence):
    return [w.casefold() for w in _WORD.findall(sentence) if w.casefold() not in _STOP]


def _bigrams(words):
    return set(zip(words, words[1:]))


def features(claim, baseline, alternative):
    """Measure lexical loss and gain. Return counts only, never text or identifiers."""
    words = _terms(claim)
    query = set(words)
    date = {w for w in query if w in _TIME or re.fullmatch(r"[12]\d{3}", w)}
    numbers = {w for w in query if w[0].isdigit()} - date
    name = {w.casefold() for w in _WORD.findall(claim) if w[0].isupper()} & query - date
    groups = (date, numbers, name, query & _SCOPE, query)
    pairs = _bigrams(words)

    def coverage(sentences):
        found, adjacent = set(), set()
        for sentence in sentences:
            tokens = _terms(sentence)
            found.update(tokens)
            adjacent.update(_bigrams(tokens))
        return [group & found for group in groups] + [pairs & adjacent]

    old, new = coverage(baseline), coverage(alternative)
    differences = []
    for a, b in zip(old, new):
        differences.extend((min(3, len(a - b)), min(3, len(b - a))))
    return (1, *differences, max(-3, min(3, len(alternative) - len(baseline))))


def preserves_cues(x):
    """Veto losing any covered date, quantity, name or scope cue."""
    return not any(x[1:9:2])


def probability(weights, x):
    """Estimate P(alternative improves recall | unequal recall), not entailment."""
    z = sum(a * b for a, b in zip(weights, x, strict=True))
    return 1 / (1 + exp(-max(-40, min(40, z))))


def fit(observations):
    """Regularized logistic regression on non-tied training pairs only."""
    rows = [(x, int(delta > 0)) for x, delta in observations if delta != 0]
    if len({y for _, y in rows}) != 2:
        raise ValueError("both outcomes required")
    weights = [0.] * len(rows[0][0])
    for _ in range(160):
        grad = [0.] * len(weights)
        for x, label in rows:
            residual = probability(weights, x) - label
            for i, v in enumerate(x):
                grad[i] += v * residual
        for i, slope in enumerate(grad):
            penalty = 0.03 * weights[i] if i else 0.
            weights[i] -= 0.15 * (slope / len(rows) + penalty)
    return tuple(weights)
