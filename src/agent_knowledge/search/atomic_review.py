"""Review two contiguous English clauses at an explicitly reviewed boundary."""

from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Clause:
    start: int
    end: int
    text: str


def split_reviewed(claim: str, boundary: int) -> tuple[Clause, Clause]:
    """Caller checks scope, attribution and subject on both sides beforehand.

    The boundary points to the start of a top-level separator. No rewriting,
    inferred subjects or punctuation repair. Offsets count Unicode code points.
    """
    if type(boundary) is not int or not 0 < boundary < len(claim):
        raise ValueError("invalid boundary")
    for separator in (", and ", " and ", ", while ", ", however ", "; "):
        if claim.startswith(separator, boundary):
            right = boundary + len(separator)
            if claim[:boundary].strip() and claim[right:].strip():
                return (Clause(0, boundary, claim[:boundary]),
                        Clause(right, len(claim), claim[right:]))
    raise ValueError("expected two clauses separated by a reviewed connector")


@dataclass(frozen=True)
class Review:
    whole: float
    parts: tuple[float, float]
    threshold: float

    @property
    def baseline(self) -> bool:
        return self.whole >= self.threshold

    @property
    def both_parts(self) -> bool:
        return min(self.parts) >= self.threshold

    @property
    def guarded(self) -> bool:
        return self.baseline and self.both_parts


def review(claim: str, boundary: int, evidence: str,
           score: Callable[[str, str], float], *, threshold: float) -> Review:
    """Score the same evidence three times. A failed check routes to review."""
    if not evidence.strip() or not 0 < threshold <= 1:
        raise ValueError("missing evidence or invalid threshold")
    left, right = split_reviewed(claim, boundary)
    values = []
    for text in (claim, left.text, right.text):
        value = score(evidence, text)
        if isinstance(value, bool) or not isfinite(value) or not 0 <= value <= 1:
            raise ValueError("invalid support score")
        values.append(value)
    return Review(values[0], (values[1], values[2]), threshold)
