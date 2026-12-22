"""Offline review of one redacted feedback case. No grants, actions or I/O.

plan_improvement accepts a dict or JSON text with schema "improvement/1",
feedback_id, base_commit and an ordered events list. Use opaque references
only. A sample ID pins the input, environment and acceptance criteria.
Commits are full lowercase Git object IDs. The first comparison pins the fix.

required_evidence is the next event template. Fill nulls from actual evidence.
Fixed values are requirements, including the expected approval and test results.
Every event has feedback_id, stage, operation_id, commit and result. Only
"success" with all evidence advances. For "failure" add only receipt_id.
For "unknown", "execution_unknown" or "pending" use just the five fields,
then append a "reconcile" event for that same operation. Preserve the prefix.
A failed case stops for review. The caller retains the history and verifies
receipts, authorization and redaction. Invalid histories raise ValueError.
"""
import json
import re


# Repeated field names bind to earlier evidence in this case.
_STAGES = {
    "reproduce": ("sample_id", "expected", "actual"),
    "diagnose": ("reproduction_id", "agent_id", "cause_id", "evidence_id"),
    "decide": ("cause_id", "chosen_id", "alternative_id", "tradeoff_id",
               "counterexample_id", "counter_expected"),
    "compare": ("chosen_id", "base_commit", "sample_id", "before", "after"),
    "counterexample": ("counterexample_id", "counter_actual"),
    "regression": ("suite_id",),
    "authorize": ("approval_id", "target_id", "decision"),
    "publish": ("approval_id", "target_id"),
    "ci": ("run_id",),
    "close": ("run_id",),
    "save_experience": ("closure_id", "record_id", "revision"),
}
_COMMON = {"feedback_id", "stage", "operation_id", "commit", "result"}


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "duplicate_field")
    return result


def _ref(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value)


def _commit(value):
    return (type(value) is str and len(value) in (40, 64) and value != "0" * len(value)
            and re.fullmatch(r"[0-9a-f]+", value))


def _bind_success(stage, event, bound):
    fields = _STAGES[stage]
    _require(event.keys() == _COMMON | {"receipt_id", *fields} and
             all(_ref(event[k]) for k in fields), "invalid_evidence")
    _require(all(event[k] == bound[k] for k in fields if k in bound), "evidence_mismatch")
    bound.update({k: event[k] for k in fields})
    if stage == "reproduce":
        _require(event["actual"] != event["expected"], "not_reproduced")
        bound.update(reproduction_id=event["receipt_id"], before=event["actual"],
                     after=event["expected"])
    elif stage == "decide":
        _require(event["chosen_id"] != event["alternative_id"], "missing_alternative")
        _require(event["counterexample_id"] != bound["sample_id"], "same_counterexample")
        bound["counter_actual"] = event["counter_expected"]
    elif stage == "close":
        bound["closure_id"] = event["receipt_id"]
    elif stage == "save_experience":
        _require(re.fullmatch(r"[0-9a-f]{64}", event["revision"]), "invalid_revision")


def plan_improvement(state: dict | str) -> dict:
    """Return stage, status and required_evidence without changing the input."""
    if type(state) is str:
        state = json.loads(state, object_pairs_hook=_object)
    _require(type(state) is dict and set(state) == {
        "schema", "feedback_id", "base_commit", "events"}, "invalid_state")
    _require(state["schema"] == "improvement/1", "invalid_schema")
    feedback, base, events = state["feedback_id"], state["base_commit"], state["events"]
    _require(_ref(feedback) and _commit(base) and type(events) is list, "invalid_state")

    bound = dict(base_commit=base, decision="approved")
    operations, receipts = set(), set()
    stages = iter(_STAGES)
    stage, commit, pending = next(stages), base, None
    for index, event in enumerate(events, 1):
        _require(type(event) is dict and _COMMON <= event.keys(), "invalid_event")
        _require(stage and event["stage"] == ("reconcile" if pending else stage), "stage_order")
        _require(event["feedback_id"] == feedback, "feedback_mismatch")
        op, version, result = event["operation_id"], event["commit"], event["result"]
        _require(_ref(op) and (op == pending if pending else op not in operations),
                 "operation_mismatch")
        operations.add(op)
        if commit is None:
            _require(_commit(version) and len(version) == len(base) and version != base,
                     "invalid_candidate")
            commit = version
        _require(version == commit, "commit_mismatch")

        if result in ("unknown", "execution_unknown", "pending"):
            _require(event.keys() == _COMMON, "invalid_pending")
            pending = op
            continue
        _require(result in ("failure", "success"), "invalid_result")
        receipt = event.get("receipt_id")
        _require(_ref(receipt) and receipt not in receipts, "invalid_receipt")
        receipts.add(receipt)
        if result == "failure":
            _require(event.keys() == _COMMON | {"receipt_id"} and index == len(events),
                     "invalid_failure")
            return dict(stage=stage, status="blocked", operation_id=op, required_evidence={})

        _bind_success(stage, event, bound)
        stage, pending = next(stages, None), None
        if stage == "compare":
            commit = None  # Pin the candidate even if its first result is unknown.

    if stage is None:
        return dict(stage="complete", status="complete", required_evidence={})
    needed = dict(feedback_id=feedback, stage="reconcile" if pending else stage,
                  operation_id=pending, commit=commit, result=None, receipt_id=None)
    needed.update({key: bound.get(key) for key in _STAGES[stage]})
    return dict(stage=stage, status="reconcile" if pending else "needs_evidence",
                required_evidence=needed)
