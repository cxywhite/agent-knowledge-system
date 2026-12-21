"""Pure comparison of already-registered structured safe claims (no extraction/I/O).

API: compare_claims(left: dict, right: dict) -> JSON-compatible dict.
Required fields: claim_id, project_id, subject_key, question_key, conclusion,
conditions, source_ids, evidence_ids, valid_time. IDs use the installation's shared
registry namespace, not project-local filenames. Keys/values are case-sensitive;
no aliases, text paraphrases, or natural-language semantics are inferred.

conclusion: a non-null JSON scalar; numbers use exact rational equality.
            Booleans and numbers are distinct.
conditions: {"equals": {"single_valued_axis": scalar, ...}} (conjunction),
            or {"all": True} for EXPLICIT unrestricted applicability.
            Omitted/None/empty conditions are unknown, never universal.
valid_time: {"start": ISO8601_with_timezone_or_None,
             "end": ISO8601_with_timezone_or_None}; interval is [start, end).
            Both keys must be explicit; None is an explicitly unbounded endpoint.
            An omitted/partial interval is unknown, not inferred from timestamps.
source_ids/evidence_ids: nonempty lists of registered reference identifiers.
supersedes: optional list of globally registered claim IDs (asserted links only).
mtime/recorded_at: optional scalar metadata, ignored when comparing claims.

Only exact equality predicates on shared, single-valued axes are supported.
All results, including exact_duplicate, describe the STRUCTURED inputs only and
are candidate_only. The caller supplies approved safe structures; this function
neither grants nor verifies permission, source identity or independent evidence.
No source ID, evidence ID, time or supersedes assertion authorizes an operation.
Every result retains both IDs, adds zero observations and chooses no winner.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math


_TEXT_FIELDS = ("claim_id", "project_id", "subject_key", "question_key")
_FIELDS = frozenset((*_TEXT_FIELDS, "conclusion", "conditions", "source_ids",
    "evidence_ids", "valid_time", "supersedes", "mtime", "recorded_at"))


def _invalid(field):
    raise ValueError("invalid_claim:" + field)


def _text(value, field):
    if (type(value) is not str or not value.strip() or value != value.strip()
            or len(value) > 512):
        _invalid(field)
    return value


def _stable(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def _atom(value, field):
    if type(value) not in (str, bool, int, float):
        _invalid(field)
    if type(value) is str and (not value.strip() or len(value) > 4096):
        _invalid(field)
    if type(value) is float and not math.isfinite(value):
        _invalid(field)
    if type(value) is int and value.bit_length() > 256:
        _invalid(field)
    if type(value) in (int, float):
        numerator, denominator = (value, 1) if type(value) is int else value.as_integer_ratio()
        return ("number", numerator, denominator)
    return _stable(value)


def _ids(value, field):
    if type(value) is not list or len(value) > 64:
        _invalid(field)
    return tuple(sorted({_text(item, field) for item in value}))


def _conditions(value):
    if value is None or value == {}:
        return None
    if type(value) is not dict:
        _invalid("conditions")
    if set(value) == {"all"} and value["all"] is True:
        return {}
    if set(value) != {"equals"} or type(value["equals"]) is not dict:
        _invalid("conditions")
    axes = value["equals"]
    if len(axes) > 32:
        _invalid("conditions")
    if not axes:
        return None
    return {_text(key, "conditions.axis"): _atom(item, "conditions.value")
            for key, item in axes.items()}


def _instant(value):
    if value is None:
        return None
    _text(value, "valid_time")
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.utcoffset() is None:
            _invalid("valid_time.timezone")
        return instant.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        _invalid("valid_time")


def _interval(value):
    if value is None:
        return None
    if type(value) is not dict or set(value) - {"start", "end"}:
        _invalid("valid_time")
    # Validate supplied endpoints even when the other endpoint is missing.
    endpoints = {key: _instant(item) for key, item in value.items()}
    if set(endpoints) != {"start", "end"}:
        return None
    start, end = endpoints["start"], endpoints["end"]
    if start is not None and end is not None and start >= end:
        _invalid("valid_time.interval")
    return start, end


def _parse(claim):
    if type(claim) is not dict or set(claim) - _FIELDS:
        _invalid("fields")
    parsed, missing = {}, []
    for field in _TEXT_FIELDS:
        value = claim.get(field)
        if value is None or value == "":
            parsed[field] = None
            missing.append(field)
        else:
            parsed[field] = _text(value, field)
    value = claim.get("conclusion")
    parsed["conclusion"] = None if value is None else _atom(value, "conclusion")
    parsed["conditions"] = _conditions(claim.get("conditions"))
    parsed["valid_time"] = _interval(claim.get("valid_time"))
    for field in ("conclusion", "conditions", "valid_time"):
        if parsed[field] is None:
            missing.append(field)
    for field in ("source_ids", "evidence_ids"):
        value = claim.get(field)
        parsed[field] = () if value is None else _ids(value, field)
        if not parsed[field]:
            missing.append(field)
    parsed["supersedes"] = _ids(claim.get("supersedes", []), "supersedes")
    if parsed["claim_id"] in parsed["supersedes"]:
        _invalid("supersedes.self")
    for field in ("mtime", "recorded_at"):
        if claim.get(field) is not None:
            _atom(claim[field], field)
    return parsed, sorted(missing)


def _scope(left, right):
    a, b = left["conditions"], right["conditions"]
    exclusive_axes = sorted(key for key in a.keys() & b.keys() if a[key] != b[key])
    time_known = left["valid_time"] is not None and right["valid_time"] is not None
    exclusive_time = False
    if time_known:
        start_a, end_a = left["valid_time"]
        start_b, end_b = right["valid_time"]
        exclusive_time = ((end_a is not None and start_b is not None and end_a <= start_b)
                          or (end_b is not None and start_a is not None and end_b <= start_a))
    if exclusive_axes or exclusive_time:
        relation = "disjoint"
    elif not time_known:
        relation = "unknown_time"
    elif a == b and left["valid_time"] == right["valid_time"]:
        relation = "same"
    else:
        relation = "overlapping"
    return relation, exclusive_axes, exclusive_time


def compare_claims(left: dict, right: dict) -> dict:
    """Return symmetric candidate relations without changing either input.

    relation is one of exact_duplicate, same_conclusion_different_conditions,
    mutually_exclusive_variants, conflict_candidate,
    overlapping_conditions_conflict_candidate, supersedes_review,
    different_question, insufficient_information. Unknown validity dates preserve
    duplicate_candidate_unknown_time, same_conclusion_unknown_time or
    potential_conflict_unknown_time; known exclusive axes still prove variants.
    supersedes_review preserves the underlying content_relation and directed
    supersedes_links. Missing fields are diagnostics; malformed/unsupported
    structures raise ValueError. No additional source access is performed.
    """
    a, missing_a = _parse(left)
    b, missing_b = _parse(right)
    missing = sorted(({"claim_id": claim["claim_id"], "fields": fields}
                      for claim, fields in ((a, missing_a), (b, missing_b)) if fields),
                     key=_stable)
    issues = []
    if a["claim_id"] is not None and a["claim_id"] == b["claim_id"] and left != right:
        issues.append("claim_id_collision")
    same_conclusion = (a["conclusion"] == b["conclusion"]
                       if a["conclusion"] is not None and b["conclusion"] is not None else None)
    scope, exclusive_axes, exclusive_time = "unknown", [], False
    hard_missing = any(set(item["fields"]) - {"valid_time"} for item in missing)
    if hard_missing or issues:
        content_relation = "insufficient_information"
    elif (a["subject_key"], a["question_key"]) != (b["subject_key"], b["question_key"]):
        content_relation = "different_question"
    else:
        scope, exclusive_axes, exclusive_time = _scope(a, b)
        if scope == "disjoint":
            content_relation = "mutually_exclusive_variants"
        elif scope == "unknown_time":
            if same_conclusion:
                content_relation = ("duplicate_candidate_unknown_time" if a["conditions"] == b["conditions"]
                                    else "same_conclusion_unknown_time")
            else:
                content_relation = "potential_conflict_unknown_time"
        elif same_conclusion:
            content_relation = ("exact_duplicate" if scope == "same"
                                else "same_conclusion_different_conditions")
        else:
            content_relation = ("conflict_candidate" if scope == "same"
                                else "overlapping_conditions_conflict_candidate")
    links = sorted(({"from_claim_id": new["claim_id"], "to_claim_id": old["claim_id"]}
                    for new, old in ((a, b), (b, a))
                    if new["claim_id"] is not None and old["claim_id"] is not None
                    and old["claim_id"] in new["supersedes"]), key=_stable)
    if len(links) == 2:
        issues.append("reciprocal_supersedes")
    return {
        "relation": "supersedes_review" if links else content_relation,
        "content_relation": content_relation,
        "scope_relation": scope,
        "same_conclusion": same_conclusion,
        "exclusive_axes": exclusive_axes,
        "exclusive_time": exclusive_time,
        "missing_fields": missing,
        "issues": sorted(issues),
        "supersedes_links": links,
        "retain_claim_ids": sorted((a["claim_id"], b["claim_id"]), key=_stable),
        "shared_source_ids": sorted(set(a["source_ids"]) & set(b["source_ids"])),
        "shared_evidence_ids": sorted(set(a["evidence_ids"]) & set(b["evidence_ids"])),
        "independent_observations_added": 0,
        "independence": "not_established",
        "verification": "candidate_only",
        "authority_effect": "none",
        "review_required": True,
        "preferred_claim_id": None,
    }
