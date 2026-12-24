"""Optional second look at authorized candidates displaced by fusion or reranking."""
from itertools import chain
from agent_knowledge.search.fusion_trial import _check_refs
from agent_knowledge.search.lookup import tokens


def supplement(query, lexical, vector, shown, *, allowed, titles, action, limit=1):
    """Return additional (id, revision) hints, never documents or permission.

    The caller supplies the latest filtered set and approved titles. Only
    promote a candidate covering a term missing from the visible titles.
    When titles are ambiguous keep the original order and abstain. Opening
    a hint still goes through selected() and the ordinary evidence checks.
    """
    if (type(query) is not str or not query.strip() or len(query) > 240
            or type(limit) is not int or not 1 <= limit <= 3
            or type(allowed) not in (set, frozenset) or type(titles) is not dict
            or not all(type(items) in (list, tuple) and len(items) <= 3
                       for items in (lexical, vector, shown))):
        raise ValueError("invalid_supplement")
    if action != "need_evidence":
        return []
    _check_refs(allowed)
    _check_refs(chain(lexical, vector, shown))
    available = set(chain(lexical, vector)) & allowed
    if not set(shown) <= available:
        raise ValueError("refresh_required")
    if not all(type(titles.get(k)) is str and 0 < len(titles[k]) <= 500 for k in available):
        raise ValueError("invalid_titles")
    covered = set().union(*(tokens(titles[k]) for k in shown))
    missing = tokens(query) - covered
    # Alternate the two streams without using labels, raw text or a model.
    order = dict.fromkeys(item for i in range(3) for seq in (lexical, vector)
                          for item in seq[i:i+1] if item in available and item not in shown)
    output = []
    while missing and order and len(output) < limit:
        key = max(order, key=lambda k: len(tokens(titles[k]) & missing))
        gain = tokens(titles[key]) & missing
        if not gain:
            break
        output.append(key)
        missing -= gain
        order.pop(key)
    return output
