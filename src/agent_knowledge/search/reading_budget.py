"""Plan a bounded second read. No text, model output or permission is returned."""
from agent_knowledge.search.reading_order import reading_order
from agent_knowledge.search.task_review import next_excerpt


def plan(ordered, *, allowed, costs, budget, missing=None, covers=None):
    """Charge the first reference, then suggest at most one more that fits.

    costs = measured standalone tokens per approved, immutable excerpt.
    Pass missing keys after reviewing the first item, or omit both missing and
    covers for the simple next-ranked control. An oversize first item requires
    paging or review. Never silently replace it with an unrelated cheap item.
    """
    refs = reading_order(ordered, allowed=allowed)
    if type(budget) is not int or budget < 0:
        raise ValueError("invalid_budget")
    if (type(costs) is not dict or set(costs) != set(refs) or
            any(type(n) is not int or n <= 0 for n in costs.values())):
        raise ValueError("invalid_costs")
    if missing is not None or covers is not None:
        if (type(missing) not in (set, frozenset) or type(covers) is not dict
                or set(covers) != set(refs)
                or any(type(v) not in (set, frozenset) for v in covers.values())):
            raise ValueError("invalid_coverage")
    if not refs or costs[refs[0]] > budget:
        return dict(refs=[], tokens=0, stop="oversize" if refs else "no_candidate")
    first = refs[0]
    remaining = budget - costs[first]
    fits = [r for r in refs[1:] if costs[r] <= remaining]
    if missing is None:
        second = fits[0] if fits else None
    else:
        second = next_excerpt(fits, covers, (), missing)
    if second is None:
        reason = "no_target" if fits or len(refs) == 1 or missing == set() else "budget"
        return dict(refs=[first], tokens=costs[first], stop=reason)
    return dict(refs=[first, second], tokens=costs[first] + costs[second], stop="pair")
