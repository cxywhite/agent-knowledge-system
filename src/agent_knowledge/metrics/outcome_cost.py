"""Task costs from delivery/outcome bindings already verified by the caller."""
from collections import Counter

from agent_knowledge.metrics import task_cost


_OUTCOMES = ("succeeded", "failed", "inconclusive", "withdrawn")


def _task(row):
    if row.keys() != {"task_id", "expected_calls"}:
        raise ValueError("invalid_task")
    return task_cost._label(row["task_id"]), task_cost._count(row["expected_calls"])


def _receipt(row):
    if row.keys() != {"receipt_id", "task_id", "knowledge_id", "revision", "outcome"}:
        raise ValueError("invalid_feedback")
    if type(row["outcome"]) is not str or row["outcome"] not in _OUTCOMES:
        raise ValueError("invalid_outcome")
    binding = tuple(task_cost._label(row[k]) for k in ("task_id", "knowledge_id", "revision"))
    return task_cost._label(row["receipt_id"]), (binding, row["outcome"])


def summarize_outcomes(tasks: list[dict], calls: list[dict], feedback: list[dict]) -> dict:
    """Count each task once. Only complete usage and settled outcomes allow a mean."""
    registered, _, _ = task_cost._index(tasks, _task)
    receipts, duplicates, conflicts = task_cost._index(feedback, _receipt)
    states = {k: "conflict" if n is None else "unknown" for k, n in registered.items()}
    orphans = set()
    # Visit every binding so a reused receipt disqualifies all affected tasks.
    for row in feedback:
        key, task, outcome = row["receipt_id"], row["task_id"], row["outcome"]
        if task not in states:
            orphans.add(key)
        elif receipts[key] is None or states[task] not in ("unknown", outcome):
            states[task] = "conflict"
        else:
            states[task] = outcome

    rated = [dict(row, accepted=states[row["task_id"]] == "succeeded") for row in tasks]
    result = task_cost.summarize(rated, calls)
    result.pop("model_contributions")
    result.pop("success_rate")
    counts = Counter(states.values())
    result.update(
        outcomes={k: counts[k] for k in (*_OUTCOMES, "unknown", "conflict")},
        receipts=len(receipts),
        duplicate_receipts=duplicates,
        conflicting_receipts=conflicts,
        orphan_receipts=len(orphans),
        feedback_complete=not orphans and counts["succeeded"] + counts["failed"] == len(states),
        usage_complete=result["usage_complete"] and not result["unattributed_calls"],
    )
    if not result["usage_complete"] or not result["feedback_complete"]:
        result["tokens_per_accepted_task"] = None
    return result
