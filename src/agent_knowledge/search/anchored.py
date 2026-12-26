"""Combine two budgeted selections from the same authorized document."""


def anchored(hybrid, graph, costs, budget):
    """Protect the first hybrid sentence, pack graph picks, then fill from hybrid."""
    if type(budget) is not int or budget < 0:
        raise ValueError("invalid budget")
    base, alternate = tuple(hybrid), tuple(graph)
    for ranking in (base, alternate):
        if any(type(i) is not int or not 0 <= i < len(costs)
               or type(costs[i]) is not int or costs[i] <= 0 for i in ranking):
            raise ValueError("unavailable sentence")
        if len(set(ranking)) != len(ranking) or sum(costs[i] for i in ranking) > budget:
            raise ValueError("invalid selection")
    if not base:
        return ()
    picked = {}
    for i in (*base[:1], *alternate, *base[1:]):
        if i not in picked and costs[i] <= budget:
            picked[i] = None
            budget -= costs[i]
    return tuple(picked)
