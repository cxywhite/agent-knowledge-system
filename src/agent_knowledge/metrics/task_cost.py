"""Per-accepted-task token costs for one batch of individual requests.

Supply one final, non-overlapping measurement per call_id. Never combine
request logs with turn, session or dashboard totals. Extra fields are rejected.
A snapshot relabelled with exactly the request fields is indistinguishable.
"""
from collections import Counter, defaultdict
from hashlib import sha256


def _count(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError("invalid_count")
    return value


def _label(value):
    if type(value) is not str or not value or value.strip() != value or not value.isprintable():
        raise ValueError("invalid_label")
    return value


def _task(row):
    if row.keys() != {"task_id", "accepted", "expected_calls"} or type(row["accepted"]) is not bool:
        raise ValueError("invalid_task")
    return _label(row["task_id"]), (row["accepted"], _count(row["expected_calls"]))


def _call(row):
    required = {"call_id", "task_id", "model"}
    counters = ("input_tokens", "output_tokens", "cached_tokens")
    if not required <= row.keys() <= required.union(counters):
        raise ValueError("invalid_call")
    task = row["task_id"]
    if task is not None:
        _label(task)
    prompt, output, cached = (None if row.get(k) is None else _count(row[k]) for k in counters)
    if prompt is not None and cached is not None and cached > prompt:
        raise ValueError("invalid_cache")
    if prompt is not None and output is not None:
        _count(prompt + output)
    return _label(row["call_id"]), (task, _label(row["model"]), prompt, output, cached)


def _index(rows, parse):
    """Count repeated observations separately from IDs with competing values."""
    if type(rows) is not list:
        raise ValueError("invalid_batch")
    versions = defaultdict(set)
    for row in rows:
        if type(row) is not dict:
            raise ValueError("invalid_row")
        key, value = parse(row)
        versions[key].add(value)
    duplicates = len(rows) - sum(map(len, versions.values()))
    index = {k: next(iter(v)) if len(v) == 1 else None for k, v in versions.items()}
    return index, duplicates, sum(v is None for v in index.values())


def summarize(tasks: list[dict], calls: list[dict]) -> dict:
    """Return JSON-safe counts and costs without task, call or model labels.

    tasks/calls count distinct IDs. Duplicates count replays and conflicts count
    ambiguous IDs. Call gaps compare each consistent task to unambiguous calls.
    Missing or null counters flag missing usage. Token sums include only known
    input + output pairs (input already includes cache). Orphans reference an
    unknown task. Explicitly unassigned calls are a separate, excluded bucket.

    A task conflict suppresses accepted_tasks, expected_calls and success_rate
    (a fraction). Explicitly expecting zero calls is valid. Both cost fields
    divide by accepted_tasks and are None on gaps, excess calls, missing usage,
    conflicts, orphans or a zero divisor. Model keys are SHA-256 hex of UTF-8
    labels. known_tokens covers registered tasks only.
    Invalid shapes, labels and unsafe counts raise ValueError.
    """
    registered, duplicate_tasks, conflicting_tasks = _index(tasks, _task)
    requests, duplicate_calls, conflicting_calls = _index(calls, _call)
    observed = Counter()
    tokens = Counter()
    missing_usage = orphan_calls = orphan_tokens = 0
    unattributed_calls = unattributed_tokens = 0
    for call in requests.values():
        if call is None:
            continue
        task, model, prompt, output, cached = call
        if None in (prompt, output, cached):
            missing_usage += 1
        total = prompt + output if prompt is not None and output is not None else 0
        if task is None:
            unattributed_calls += 1
            unattributed_tokens += total
        elif task not in registered:
            orphan_calls += 1
            orphan_tokens += total
        else:
            observed[task] += 1
            tokens[model] += total

    accepted = expected = missing = extra = 0
    for key, task in registered.items():
        if task is None:
            continue
        passed, needed = task
        accepted += passed
        expected += needed
        gap = needed - observed[key]
        missing += max(gap, 0)
        extra += max(-gap, 0)

    _count(expected)
    known = _count(sum(tokens.values()))
    complete = not (conflicting_tasks or conflicting_calls or orphan_calls
                    or missing or extra or missing_usage)
    publish = complete and accepted > 0
    contributions = None
    if publish:
        contributions = {sha256(model.encode()).hexdigest(): amount / accepted
                         for model, amount in sorted(tokens.items())}
    return {
        "tasks": len(registered),
        "accepted_tasks": None if conflicting_tasks else accepted,
        "success_rate": accepted / len(registered) if registered and not conflicting_tasks else None,
        "expected_calls": None if conflicting_tasks else expected,
        "calls": len(requests),
        "attributed_calls": observed.total(),
        "duplicate_tasks": duplicate_tasks,
        "duplicate_calls": duplicate_calls,
        "conflicting_tasks": conflicting_tasks,
        "conflicting_calls": conflicting_calls,
        "missing_calls": missing,
        "extra_calls": extra,
        "missing_usage_calls": missing_usage,
        "orphan_calls": orphan_calls,
        "orphan_tokens": _count(orphan_tokens),
        "unattributed_calls": unattributed_calls,
        "unattributed_tokens": _count(unattributed_tokens),
        "known_tokens": known,
        "usage_complete": complete,
        "tokens_per_accepted_task": known / accepted if publish else None,
        "model_contributions": contributions,
    }
