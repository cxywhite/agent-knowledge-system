"""Offline, single-question comparison of two independently retrieved shortlists."""
from itertools import chain
from math import isfinite


def _check_refs(refs):
    revisions = {}
    for ref in refs:
        if (type(ref) is not tuple or len(ref) != 2 or
                not all(type(s) is str and s and s == s.strip() and s.isprintable() for s in ref)):
            raise ValueError("invalid_reference")
        key, revision = ref
        if revisions.setdefault(key, revision) != revision:
            raise ValueError("multiple_revisions")


def _rrf(first, second):
    # Stable sort gives the first channel priority on equal scores.
    scores = {}
    for ranking in (first, second):
        for rank, ref in enumerate(ranking, 1):
            scores[ref] = scores.get(ref, 0) + 1 / (60 + rank)
    return sorted(scores, key=scores.__getitem__, reverse=True)


def _rerank(baseline, scores):
    if type(scores) is not dict:
        raise ValueError("invalid_scores")
    _check_refs(scores)
    for value in scores.values():
        if type(value) is not int and not (type(value) is float and isfinite(value)):
            raise ValueError("invalid_score")
    if set(baseline) - scores.keys():
        raise ValueError("missing_score")
    # Score keys cannot add candidates. Ties retain RRF order.
    return sorted(baseline, key=scores.__getitem__, reverse=True)


def evaluate(lexical, vector, *, allowed, relevant, kind="general", model_scores=None):
    """Compare top three results for one synthetic question, using (id, revision) pairs.

    The caller supplies a trusted set of current, authorized revisions satisfying
    all hard filters. Both lists must already be retrieved within that scope.
    Only an explicit exact-term question switches RRF ties to lexical priority.
    Optional relevance scores must cover the full eligible union. Labels are
    scoped separately and used only for measurement. Gains and losses count
    relevant references entering and leaving the baseline top three.
    """
    if type(allowed) not in (set, frozenset) or type(relevant) not in (set, frozenset):
        raise ValueError("invalid_scope_or_labels")
    if type(lexical) not in (list, tuple) or type(vector) not in (list, tuple):
        raise ValueError("invalid_shortlist")
    if type(kind) is not str or kind not in ("general", "exact"):
        raise ValueError("invalid_kind")
    _check_refs(allowed)
    _check_refs(chain(lexical, vector))
    _check_refs(relevant)

    # Restrict and coalesce each list before assigning any rank positions.
    lexical = dict.fromkeys(ref for ref in lexical if ref in allowed)
    vector = dict.fromkeys(ref for ref in vector if ref in allowed)
    baseline = _rrf(vector, lexical)
    by_kind = _rrf(lexical, vector) if kind == "exact" else baseline
    rankings = {"rrf": baseline, "by_kind": by_kind}
    if model_scores is not None:
        rankings["reranked"] = _rerank(baseline, model_scores)

    targets = relevant & allowed
    covered = targets.intersection(baseline)
    base_hits = covered.intersection(baseline[:3])
    result = dict(union_size=len(baseline), relevant_count=len(targets),
                  union_hits=len(covered), recall_misses=len(targets - covered),
                  union_recall=len(covered) / len(targets) if targets else None)
    for name, ranking in rankings.items():
        top3 = ranking[:3]
        hits = covered.intersection(top3)
        result[name] = dict(top3=top3, hits=len(hits), ranking_losses=len(covered - hits),
                            gained=len(hits - base_hits), lost=len(base_hits - hits))
    return result
