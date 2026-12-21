"""Pure applicability truth table for already authorized, validated entries.

All preconditions and exclusions are hard constraints. Ordered comparisons are
numeric only; version strings and unfamiliar predicates remain unknown. Evidence
uses declared source identities, never body equality or the number of relays.
The caller supplies the latest trusted control overlay and retains responsibility
for authorization, evidence verification, and control freshness.
"""

from copy import deepcopy
import math

from agent_knowledge.storage.safeio import KBError


RULE_VERSION = "applicability-v1"
_OPERATORS = {"eq", "ne", "in", "not_in", "gte", "lte"}
_PURPOSES = {"reference", "reuse", "recommend", "recommendation", "execute"}
_VERIFICATION = {"observed": 1, "source_backed": 1, "reproduced": 2}
_ABSENT = object()


def _issue(field, reason, **details):
    return {"field": field, "reason": reason, "required": True, **details}


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _equal(left, right):
    if _number(left) and _number(right):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(left[key], right[key]) for key in left)
    return left == right


def _lookup(environment, field):
    if field in environment:
        return environment[field]
    value = environment
    for part in field.split("."):
        if not isinstance(value, dict) or part not in value:
            return _ABSENT
        value = value[part]
    return value


def _predicate(condition, environment):
    if not isinstance(condition, dict):
        return None, _issue("condition", "invalid_condition")
    field, op = condition.get("field"), condition.get("op")
    details = {"op": deepcopy(op), "value": deepcopy(condition.get("value"))}
    if not isinstance(field, str) or not field or "value" not in condition:
        return None, _issue("condition", "invalid_condition", **details)
    if not isinstance(op, str) or op not in _OPERATORS:
        return None, _issue(field, "unsupported_operator", **details)
    actual = _lookup(environment, field)
    if actual is _ABSENT or actual is None:
        return None, _issue(field, "missing_environment", **details)
    expected = condition["value"]
    details["actual"] = deepcopy(actual)
    if op in {"in", "not_in"}:
        if not isinstance(expected, list):
            return None, _issue(field, "invalid_membership_operand", **details)
        answer = any(_equal(actual, item) for item in expected)
        answer = answer if op == "in" else not answer
    elif op in {"gte", "lte"}:
        if not _number(actual) or not _number(expected):
            return None, _issue(field, "unsupported_ordered_comparison", **details)
        answer = actual >= expected if op == "gte" else actual <= expected
    else:
        answer = _equal(actual, expected)
        answer = answer if op == "eq" else not answer
    return answer, _issue(field, "matched" if answer else "condition_not_met", **details)


def _conditions(meta, environment, matched, violated, missing):
    preconditions = meta.get("preconditions")
    if not isinstance(preconditions, list) or not preconditions:
        missing.append(_issue("preconditions", "missing_conditions"))
    groups = [("precondition", preconditions), ("excluded", meta.get("excluded_conditions", []))]
    platforms = meta.get("platforms", [])
    if platforms:
        groups.append(("platform", [{"field": "platform", "op": "in", "value": platforms}]))
    for kind, conditions in groups:
        if not isinstance(conditions, list):
            if kind != "precondition":
                missing.append(_issue(kind, "invalid_conditions"))
            continue
        for condition in conditions:
            answer, detail = _predicate(condition, environment)
            detail["condition_kind"] = kind
            if answer is None:
                missing.append(detail)
            elif (kind == "excluded" and answer) or (kind != "excluded" and not answer):
                detail["reason"] = "excluded_condition" if kind == "excluded" else "condition_not_met"
                violated.append(detail)
            else:
                detail["reason"] = "exclusion_clear" if kind == "excluded" else "matched"
                matched.append(detail)
    if meta.get("component_versions"):
        missing.append(_issue("component_versions", "unsupported_version_rules"))


def _evidence(meta, missing):
    references = meta.get("evidence_refs", [])
    if not isinstance(references, list):
        missing.append(_issue("evidence_refs", "invalid_evidence"))
        references = []
    sources = set()
    for number, reference in enumerate(references):
        if not isinstance(reference, dict):
            missing.append(_issue("evidence_refs", "invalid_evidence", index=number))
            continue
        valid = all(isinstance(reference.get(key), str) and reference[key].strip()
                    for key in ("id", "source_id", "summary"))
        valid = valid and reference.get("available", True) is True
        valid = valid and reference.get("missing", False) is False
        if valid:
            sources.add(reference["source_id"])
        else:
            missing.append(_issue("evidence_refs", "unavailable_evidence", index=number,
                                  required=reference.get("required", False) is not False))
    verification = meta.get("verification")
    minimum = _VERIFICATION.get(verification) if isinstance(verification, str) else None
    if minimum is None:
        missing.append(_issue("verification", "unsupported_or_proposed_verification"))
    elif len(sources) < minimum:
        missing.append(_issue("evidence_refs", "insufficient_independent_evidence",
                              minimum=minimum, actual=len(sources)))
    return {
        "verification": deepcopy(verification), "references": deepcopy(references),
        "independent_sources": sorted(sources), "independent_count": len(sources),
        "tested_scope": deepcopy(meta.get("tested_scope", [])),
        "verified_scope": deepcopy(meta.get("verified_scope", [])),
    }


def _relevant_dispute(dispute, purpose):
    if not isinstance(dispute, dict):
        return True
    if dispute.get("relevant") is False:
        return False
    if dispute.get("status") in ("resolved", "withdrawn", "dismissed"):
        return False
    purposes = dispute.get("purposes")
    return not isinstance(purposes, list) or not purposes or purpose in purposes


def assess(entry, environment: dict, purpose="reference", control=None) -> dict:
    """Known violation > required unknown > applicable; execution is never granted.

    Observed/source-backed entries need one declared source; reproduced entries
    need two distinct sources. Missing optional references remain visible. Current
    deprecation, supersession, or a relevant unresolved dispute blocks a positive
    assessment even when the body revision still says active.
    """
    if not isinstance(environment, dict):
        raise KBError("invalid_environment")
    if control is not None and not isinstance(control, dict):
        raise KBError("invalid_control")
    meta, control = entry["meta"], {} if control is None else control
    matched, violated, missing = [], [], []
    _conditions(meta, environment, matched, violated, missing)
    evidence_scope = _evidence(meta, missing)
    if not isinstance(purpose, str) or purpose not in _PURPOSES:
        missing.append(_issue("purpose", "unsupported_purpose"))
    lifecycle = control.get("lifecycle", meta.get("lifecycle"))
    if lifecycle in ("deprecated", "superseded"):
        violated.append(_issue("lifecycle", "recommendation_blocked", actual=lifecycle))
    elif lifecycle != "active":
        missing.append(_issue("lifecycle", "unknown_lifecycle"))
    disputes = control.get("disputes", meta.get("disputes", meta.get("dispute_refs", [])))
    if not isinstance(disputes, list):
        missing.append(_issue("disputes", "invalid_disputes"))
        disputes = []
    for number, dispute in enumerate(disputes):
        if _relevant_dispute(dispute, purpose):
            violated.append(_issue("disputes", "relevant_dispute", index=number))
    state = "inapplicable" if violated else (
        "unknown" if any(item["required"] for item in missing) else "applicable"
    )
    result = {
        "id": entry["id"], "revision": entry["revision"], "purpose": deepcopy(purpose),
        "state": state, "matched": matched, "violated": violated, "missing": missing,
        "evidence_scope": evidence_scope, "rule_version": RULE_VERSION,
        "lifecycle": deepcopy(lifecycle), "disputes": deepcopy(disputes),
        "control_checkpoint": deepcopy(control.get("checkpoint")),
        "allowed_uses": ["reference", "recommendation"] if state == "applicable" else ["reference"],
        "execution_authorized": False,
    }
    validate_response(result)
    return result


def validate_response(result):
    """Return True for a coherent response; raise KBError for contradictions.

    This checks response consistency, not the authenticity of external evidence
    or caller permissions. Missing.required defaults to True for older clients.
    """
    if not isinstance(result, dict):
        raise KBError("invalid_assessment_response")
    state = result.get("state")
    if state not in ("applicable", "inapplicable", "unknown"):
        raise KBError("invalid_assessment_state")
    if result.get("rule_version") != RULE_VERSION:
        raise KBError("unsupported_rule_version")
    for name in ("matched", "violated", "missing"):
        if not isinstance(result.get(name), list) or any(not isinstance(item, dict) for item in result[name]):
            raise KBError("invalid_assessment_conditions")
    if result.get("execution_authorized") is not False:
        raise KBError("assessment_cannot_authorize_execution")
    evidence = result.get("evidence_scope")
    if not isinstance(evidence, dict) or not isinstance(result.get("disputes"), list):
        raise KBError("invalid_assessment_evidence_or_disputes")
    if not isinstance(result.get("allowed_uses"), list):
        raise KBError("invalid_allowed_uses")
    if any(use not in ("reference", "recommendation") for use in result["allowed_uses"]):
        raise KBError("invalid_allowed_uses")
    required_missing = any(item.get("required", True) is not False for item in result["missing"])
    if state == "applicable":
        if result["violated"] or required_missing or not result["matched"]:
            raise KBError("contradictory_applicable_response")
        if result.get("lifecycle") != "active" or any(
                _relevant_dispute(dispute, result.get("purpose")) for dispute in result["disputes"]):
            raise KBError("blocked_applicable_response")
        evidence_missing = []
        checked = _evidence({"evidence_refs": evidence.get("references"),
                             "verification": evidence.get("verification")}, evidence_missing)
        if (any(item["required"] for item in evidence_missing)
                or type(evidence.get("independent_count")) is not int
                or evidence.get("independent_count") != checked["independent_count"]
                or evidence.get("independent_sources") != checked["independent_sources"]):
            raise KBError("contradictory_evidence_scope")
        if not isinstance(result.get("purpose"), str) or result["purpose"] not in _PURPOSES:
            raise KBError("unsupported_purpose")
    elif state == "inapplicable":
        if not result["violated"]:
            raise KBError("inapplicable_without_violation")
    elif result["violated"] or not required_missing:
        raise KBError("contradictory_unknown_response")
    if state != "applicable" and "recommendation" in result["allowed_uses"]:
        raise KBError("blocked_recommendation")
    return True
