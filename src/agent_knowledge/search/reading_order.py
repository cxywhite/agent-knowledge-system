"""Order already authorized references for reading, without making adoption decisions."""
from itertools import chain

from agent_knowledge.search.fusion_trial import _check_refs, _rrf


_MAX_CANDIDATES = 512


def _validate(allowed, *rankings):
    if type(allowed) not in (set, frozenset):
        raise ValueError("invalid_scope")
    if any(type(items) not in (list, tuple) or len(items) > _MAX_CANDIDATES
           for items in rankings):
        raise ValueError("invalid_shortlist")
    _check_refs(chain(allowed, *rankings))
    if any(not allowed.issuperset(items) for items in rankings):
        raise ValueError("outside_scope")


def reading_order(candidates, *, allowed, scores=None, mode="original") -> list[tuple[str, str]]:
    """Keep the first occurrence of every (id, revision) in the authorized list.

    Scores map shortlisted references to (support, useful) probabilities.
    A missing key or None in the chosen column sorts last. Ties and unscored
    items retain their input order. Validate both columns even in original mode.
    """
    if type(mode) is not str or mode not in ("original", "support", "useful"):
        raise ValueError("invalid_mode")
    _validate(allowed, candidates)
    order = dict.fromkeys(candidates)
    if scores is None:
        return list(order)
    if type(scores) is not dict or len(scores) > len(order):
        raise ValueError("invalid_scores")
    _check_refs(scores)
    if not scores.keys() <= order.keys():
        raise ValueError("score_outside_shortlist")
    for pair in scores.values():
        if (type(pair) is not tuple or len(pair) != 2 or
                not all(x is None or (type(x) in (int, float) and 0 <= x <= 1) for x in pair)):
            raise ValueError("invalid_score")
    if mode == "original":
        return list(order)

    column = 0 if mode == "support" else 1

    def priority(ref):
        value = scores.get(ref, (None, None))[column]
        return value is not None, value

    return sorted(order, key=priority, reverse=True)


def merge_rankings(lexical, vector, *, allowed, kind="general") -> list[tuple[str, str]]:
    """Fuse two existing rankings for reading_order. Exact queries favor lexical ties."""
    if type(kind) is not str or kind not in ("general", "exact"):
        raise ValueError("invalid_kind")
    _validate(allowed, lexical, vector)
    lexical, vector = dict.fromkeys(lexical), dict.fromkeys(vector)
    if len(lexical.keys() | vector.keys()) > _MAX_CANDIDATES:
        raise ValueError("invalid_shortlist")
    return _rrf(lexical, vector) if kind == "exact" else _rrf(vector, lexical)
