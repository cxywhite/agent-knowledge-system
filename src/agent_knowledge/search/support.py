"""Offline support checks on authorized, current, upstream-verified projections.

Each conclusion is defined by a conjunction of single-valued facts. Subject,
fact, value, IDs and condition axes/values are exact, nonempty string keys.
For a method or analogy, subject and fact identify its reviewed target.
Only the caller can establish provenance, applicability axes and index coverage.
"""

_FIELDS = {"subject", "fact", "kind", "conditions", "value", "source_id", "evidence_id",
           "score", "model_score"}
_DIRECT = ("value", "source_id", "evidence_id")


def _key(value):
    return type(value) is str and bool(value) and value == value.strip()


def _mapping(data):
    return type(data) is dict and all(_key(k) and _key(v) for k, v in data.items())


def _check(row):
    if (type(row) is not dict or row.keys() - _FIELDS
            or not _key(row.get("subject")) or not _key(row.get("fact"))
            or row.get("kind") not in ("direct", "method", "analogy", "hint", "model")
            or (row.get("conditions") is not None and not _mapping(row["conditions"]))
            or any(row.get(k) is not None and not _key(row[k]) for k in _DIRECT)):
        raise ValueError("invalid_fragment")


def _lead(row, conditions):
    """Return the barrier to direct use, or None for a scoped observation."""
    ref = dict(source_id=row.get("source_id"), evidence_id=row.get("evidence_id"))
    if row["kind"] != "direct":
        return dict(ref, reason=row["kind"])

    scope = row.get("conditions") or {}
    missing = [key for key in _DIRECT if not row.get(key)]
    if scope == conditions and not missing:
        return None
    detail = dict(ref, value=row.get("value"), missing=missing)
    if scope == conditions:
        return dict(detail, reason="missing_evidence")
    disjoint = any(scope[k] != conditions[k] for k in scope.keys() & conditions.keys())
    return dict(detail, reason="other_conditions" if disjoint else "unknown_scope",
                expected=conditions.copy(), actual=scope.copy())


def _gap(expected, values, leads):
    if len(values) > 1:
        return "conflict"
    if not values:
        return "needs_direct_evidence" if leads else "missing_fact"
    if expected not in values:
        return "counterexample"
    # A contrary direct claim needs review until its scope and evidence are known.
    if any(item["reason"] in ("unknown_scope", "missing_evidence")
           and item["value"] not in (None, expected) for item in leads):
        return "unresolved_counterexample"
    return None


def assess_support(requirements: dict, fragments: list, *, subject: str, conditions: dict,
                   index_complete: bool) -> dict:
    """Check {conclusion: {fact: expected_value}} for one subject and exact scope.

    A fragment names subject, fact and kind. Direct observations require the
    exact conditions, a value, source_id and evidence_id. Methods, analogies,
    hints and model predictions are leads only. Scores are ignored. Evidence
    groups (source_id, evidence_id) pairs by fact and observed value, keeping
    both sides of disagreements.

    States are sufficient (all conclusions), related (partial or leads only)
    and none (no relevant material within this projection). Incomplete retrieval
    raises ValueError before any knowledge judgment.
    """
    if index_complete is not True:
        raise ValueError("index_not_complete")
    if (not _key(subject) or not conditions or not _mapping(conditions)
            or type(fragments) is not list):
        raise ValueError("invalid_support_request")
    if (type(requirements) is not dict or not requirements
            or any(not _key(c) or not facts or not _mapping(facts)
                   for c, facts in requirements.items())):
        raise ValueError("invalid_requirements")

    needed = {fact for facts in requirements.values() for fact in facts}
    evidence, leads = {}, {}
    for row in fragments:
        _check(row)
        fact = row["fact"]
        if row["subject"] != subject or fact not in needed:
            continue
        lead = _lead(row, conditions)
        if lead is not None:
            leads.setdefault(fact, []).append(lead)
        else:
            values = evidence.setdefault(fact, {})
            values.setdefault(row["value"], set()).add((row["source_id"], row["evidence_id"]))

    supported, missing = [], {}
    for conclusion, facts in requirements.items():
        gaps = {}
        for fact, expected in facts.items():
            reason = _gap(expected, evidence.get(fact, {}), leads.get(fact, ()))
            if reason:
                gaps[fact] = dict(expected=expected, reason=reason)
        if gaps:
            missing[conclusion] = gaps
        else:
            supported.append(conclusion)

    state = "sufficient"
    if missing:
        state = "related" if evidence or leads else "none"
    refs = {fact: {value: sorted(pairs) for value, pairs in values.items()}
            for fact, values in evidence.items()}
    return dict(state=state, supported=supported, missing=missing, evidence=refs, leads=leads)
