"""Deterministic windows, pinned baselines and quality gates over detached data.

Decisions are candidate eligibility only. Authentication, append-only membership,
cooldowns, budgets, fixed evaluation registration and review belong to trusted
controllers. Nothing here reads a clock, Store, task text or external resource.
"""
from __future__ import annotations

import copy

from agent_knowledge.adaptive.contract import (SCHEMA, MAX_ROWS, WINDOW_SIZE, MIN_COMPLETE, BASELINE_WINDOWS,
                                FEEDBACK, rule, scope_id, snapshot_dict)
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.usage.contract import enum, identifier, require, sha, shape

_QUALITY_FLAGS = ("reachable", "conditions_preserved", "evidence_preserved",
                  "controls_preserved", "aliases_preserved")
_ROLES = ("tuning", "holdout", "rare", "exception")


def _window(rows, sid, start):
    end = start + WINDOW_SIZE - 1
    wid = digest(canonical({"scope_id": sid, "start_sequence": start, "end_sequence": end}))
    complete = [row for row in rows if row["complete"]]
    count = len(complete)
    cost = sum(row["reading_cost"] for row in complete)
    fallbacks = sum(row["fallback"] for row in complete)
    closed = len(rows) == WINDOW_SIZE
    return {"id": wid, "revision": digest(canonical({"id": wid, "rows": rows})),
            "start_sequence": start, "end_sequence": end, "closed": closed,
            "qualified": closed and count >= MIN_COMPLETE,
            "registered_tasks": len(rows), "complete_tasks": count,
            "missing_tasks": len(rows) - count, "reading_cost_total": cost,
            "fallback_tasks": fallbacks, "mean_reading_cost": cost / count if count else None,
            "fallback_ratio": fallbacks / count if count else None,
            "feedback_counts": {name: sum(row["feedback"] == name for row in rows) for name in FEEDBACK}}


def _baseline(windows, sid, revision, start, input_digest):
    selected = [window for window in windows if window["qualified"]][:BASELINE_WINDOWS]
    if len(selected) != BASELINE_WINDOWS:
        return None
    result = {"schema": SCHEMA, "scope_id": sid, "rule_revision": revision,
              "start_sequence": start,
              "windows": [{"id": row["id"], "revision": row["revision"]} for row in selected],
              "complete_tasks": sum(row["complete_tasks"] for row in selected),
              "reading_cost_total": sum(row["reading_cost_total"] for row in selected),
              "fallback_tasks": sum(row["fallback_tasks"] for row in selected),
              "input_digest": input_digest}
    result["digest"] = digest(canonical(result))
    return result


def _checked_baseline(value):
    shape(value, {"schema", "scope_id", "rule_revision", "start_sequence", "windows",
                  "complete_tasks", "reading_cost_total", "fallback_tasks", "input_digest", "digest"})
    require(type(value["schema"]) is str and value["schema"] == SCHEMA, "invalid_adaptive_baseline")
    for field in ("scope_id", "rule_revision", "input_digest", "digest"):
        sha(value[field])
    require(type(value["start_sequence"]) is int and value["start_sequence"] >= 1,
            "invalid_adaptive_baseline")
    require(type(value["windows"]) is list and len(value["windows"]) == BASELINE_WINDOWS,
            "invalid_adaptive_baseline")
    for window in value["windows"]:
        shape(window, {"id", "revision"})
        sha(window["id"])
        sha(window["revision"])
    require(len({window["id"] for window in value["windows"]}) == BASELINE_WINDOWS,
            "invalid_adaptive_baseline")
    for field in ("complete_tasks", "reading_cost_total", "fallback_tasks"):
        require(type(value[field]) is int and value[field] >= 0, "invalid_adaptive_baseline")
    require(BASELINE_WINDOWS * MIN_COMPLETE <= value["complete_tasks"] <= BASELINE_WINDOWS * WINDOW_SIZE
            and value["fallback_tasks"] <= value["complete_tasks"], "invalid_adaptive_baseline")
    require(value["digest"] == digest(canonical({key: item for key, item in value.items() if key != "digest"})),
            "invalid_adaptive_baseline")
    return copy.deepcopy(value)


def _baseline_changed(baseline, windows, sid, revision, start):
    if (baseline["scope_id"], baseline["rule_revision"], baseline["start_sequence"]) != (sid, revision, start):
        return True
    lookup = {window["id"]: window for window in windows}
    selected = [lookup.get(window["id"]) for window in baseline["windows"]]
    if any(row is None or not row["qualified"] or row["revision"] != pinned["revision"]
           for row, pinned in zip(selected, baseline["windows"])):
        return True
    if [row["start_sequence"] for row in selected] != sorted(row["start_sequence"] for row in selected):
        return True
    return any(baseline[field] != sum(row[field] for row in selected)
               for field in ("complete_tasks", "reading_cost_total", "fallback_tasks"))


def _combine(cost, fallback):
    """The five v2.2 combinations; None represents an unknown signal."""
    if cost is True or fallback is True:
        return "trigger", "partial" if cost is None or fallback is None else "complete"
    if cost is False and fallback is False:
        return "no_trigger", "complete"
    if cost is None and fallback is None:
        return "insufficient_data", "insufficient"
    return "insufficient_data", "partial"


def project(snapshot_dict, rule_dict, baseline=None, *, start_sequence=1):
    """Return fixed 20-task windows and the latest consecutive closed comparison.

    Window means/ratios are display values; decisions use integer products.
    An open window's missing_tasks counts registered incomplete tasks, not future
    registrations. Baselines retain their original input_digest and exact three
    window revisions. Current checkpoint changes still alter input_digest so the
    controller can invalidate stale candidates without inventing new members.
    """
    # Keep the public parameter name from the integration contract.
    from agent_knowledge.adaptive.contract import snapshot_dict as checked_snapshot
    source = checked_snapshot(snapshot_dict)
    rules = rule(rule_dict)
    require(type(start_sequence) is int and 1 <= start_sequence <= len(source["rows"]) + 1,
            "invalid_observation_start")
    sid = scope_id(source["scope"])
    revision = digest(canonical(rules))
    input_digest = digest(canonical({"snapshot": source, "rule": rules, "start_sequence": start_sequence}))
    rows = source["rows"]
    windows = [_window(rows[start - 1:start - 1 + WINDOW_SIZE], sid, start)
               for start in range(start_sequence, len(rows) + 1, WINDOW_SIZE)]
    pinned = (_checked_baseline(baseline) if baseline is not None else
              _baseline(windows, sid, revision, start_sequence, input_digest))
    changed = pinned is not None and _baseline_changed(pinned, windows, sid, revision, start_sequence)
    result = {"scope_id": sid, "rule_revision": revision, "input_digest": input_digest,
              "windows": windows, "baseline": pinned, "baseline_changed": changed,
              "decision": "insufficient_data", "data_status": "insufficient",
              "signals": {"cost": None, "fallback": None}, "reason_codes": []}
    reasons = result["reason_codes"]
    if pinned is None:
        reasons.append("baseline_insufficient")
        return result
    if changed:
        reasons.append("baseline_changed")
        return result
    last_baseline = max(row["end_sequence"] for row in windows
                        if row["id"] in {item["id"] for item in pinned["windows"]})
    closed = [row for row in windows if row["closed"] and row["start_sequence"] > last_baseline]
    needed = rules["consecutive_windows"]
    recent = closed[-needed:]
    if len(recent) != needed:
        reasons.append("consecutive_windows_insufficient")
        return result
    if not all(row["qualified"] for row in recent):
        reasons.append("window_coverage_insufficient")
        return result
    n, cost_total, fallback_total = (pinned[key] for key in
                                    ("complete_tasks", "reading_cost_total", "fallback_tasks"))
    cost = None if cost_total == 0 else all(
        row["reading_cost_total"] * n * 1000 >=
        cost_total * row["complete_tasks"] * rules["cost_ratio_milli"] for row in recent)
    fallback = all(row["fallback_tasks"] * 10 >= row["complete_tasks"] * 3 and
                   (row["fallback_tasks"] * n - fallback_total * row["complete_tasks"]) * 10 >=
                   row["complete_tasks"] * n for row in recent)
    if cost is None:
        reasons.append("zero_cost_baseline")
    if cost is True:
        reasons.append("cost_threshold_met")
    if fallback is True:
        reasons.append("fallback_threshold_met")
    if cost is False and fallback is False:
        reasons.append("thresholds_not_met")
    result["signals"] = {"cost": cost, "fallback": fallback}
    result["decision"], result["data_status"] = _combine(cost, fallback)
    return result


def _cases(values):
    require(type(values) is list and len(values) <= MAX_ROWS, "invalid_quality_cases")
    result, seen = [], set()
    for row in values:
        shape(row, {"case_id", "role", "before_cost", "after_cost", "before_fallback", "after_fallback",
                    *_QUALITY_FLAGS})
        identifier(row["case_id"])
        require(row["case_id"] not in seen, "duplicate_quality_case")
        seen.add(row["case_id"])
        enum(row["role"], _ROLES)
        for field in ("before_cost", "after_cost"):
            require(type(row[field]) is int and row[field] >= 0, "invalid_quality_cost")
        for field in ("before_fallback", "after_fallback", *_QUALITY_FLAGS):
            require(type(row[field]) is bool, "invalid_quality_flag")
        result.append(dict(row))
    return sorted(result, key=lambda row: row["case_id"])


def quality_dataset_digest(cases):
    """SHA256 of sorted [{case_id,role,before_cost,before_fallback}, ...].

    The controller pins this digest before tuning or receiving after metrics.
    This helper accepts full quality cases and never authenticates the dataset.
    """
    rows = _cases(cases)
    return digest(canonical([{key: row[key] for key in
                              ("case_id", "role", "before_cost", "before_fallback")} for row in rows]))


def quality(evidence, *, statistical=True):
    """Require held-out/rare/exception coverage and preservation for every case.

    Performance compares the same fixed case set with equal case weighting.
    A zero before metric has no relative improvement; its after value may not
    increase. A case-based check (statistical=False) still requires all coverage
    and preservation gates. No result is a reviewer or publication grant.
    """
    require(type(statistical) is bool, "invalid_quality_mode")
    shape(evidence, {"dataset_digest", "cases"})
    sha(evidence["dataset_digest"])
    rows = _cases(evidence["cases"])
    require(evidence["dataset_digest"] == quality_dataset_digest(rows), "quality_dataset_mismatch")
    reasons = []
    counts = {role: sum(row["role"] == role for row in rows) for role in _ROLES}
    for role in ("holdout", "rare", "exception"):
        if not counts[role]:
            reasons.append("missing_" + role)
    for field in _QUALITY_FLAGS:
        if not all(row[field] for row in rows):
            reasons.append("quality_" + field + "_failed")
    before_cost = sum(row["before_cost"] for row in rows)
    after_cost = sum(row["after_cost"] for row in rows)
    before_fallback = sum(row["before_fallback"] for row in rows)
    after_fallback = sum(row["after_fallback"] for row in rows)
    cost_improved = before_cost > 0 and after_cost * 100 <= before_cost * 85
    fallback_improved = before_fallback > 0 and after_fallback * 100 <= before_fallback * 85
    if statistical:
        if after_cost > before_cost:
            reasons.append("reading_cost_regressed")
        if after_fallback > before_fallback:
            reasons.append("fallback_regressed")
        if not (cost_improved or fallback_improved):
            reasons.append("minimum_improvement_not_met")
    count = len(rows)
    metrics = {"cases": count, "role_counts": counts,
               "before_cost_total": before_cost, "after_cost_total": after_cost,
               "before_mean_reading_cost": before_cost / count if count else None,
               "after_mean_reading_cost": after_cost / count if count else None,
               "before_fallback_tasks": before_fallback, "after_fallback_tasks": after_fallback,
               "cost_improvement_ratio": (before_cost - after_cost) / before_cost if before_cost else None,
               "fallback_improvement_ratio": ((before_fallback - after_fallback) / before_fallback
                                              if before_fallback else None),
               "cost_improved_15_percent": cost_improved,
               "fallback_improved_15_percent": fallback_improved}
    return {"passed": not reasons, "reasons": reasons, "metrics": metrics}
