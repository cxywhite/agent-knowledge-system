"""Budgeted local context for an already authorized, single document."""

from collections.abc import Sequence, Set


def expand_adjacent(
    selected: Sequence[int],
    matches: Sequence[Set[str]],
    costs: Sequence[int],
    budget: int,
) -> tuple[int, ...]:
    """Keep the first pick, optionally adding one of its direct neighbors.

    Pass the original document order, query-term intersections per sentence
    and whole-sentence costs including separators. Use zero cost for excluded
    positions, preserving gaps. The input ranking is already budgeted.
    """
    picks = tuple(selected)
    n = len(costs)
    if len(matches) != n or budget < 0 or any(c < 0 for c in costs):
        raise ValueError("invalid document or budget")
    if len(set(picks)) != len(picks) or any(
        not 0 <= i < n or not costs[i] for i in picks
    ):
        raise ValueError("invalid selection")
    used = sum(costs[i] for i in picks)
    if used > budget:
        raise ValueError("selection exceeds budget")
    if not picks:
        return picks

    anchor = picks[0]
    covered = set().union(*(matches[i] for i in picks))
    options = []
    for j in (anchor - 1, anchor + 1):
        if not 0 <= j < n or j in picks or not costs[j]:
            continue
        extra = matches[j] - matches[anchor]
        if not extra:
            continue
        replace = used + costs[j] > budget
        if replace:
            if len(picks) == 1 or used - costs[picks[-1]] + costs[j] > budget:
                continue
            retained = set().union(*(matches[i] for i in picks[:-1]))
            if not covered <= retained | matches[j]:
                continue
        # Prefer an append, then more new coverage, more local context and lower cost.
        options.append((replace, -len(extra - covered), -len(extra), costs[j], j))
    if not options:
        return picks
    replace, _, _, _, neighbor = min(options)
    return (picks[:-1] if replace else picks) + (neighbor,)
