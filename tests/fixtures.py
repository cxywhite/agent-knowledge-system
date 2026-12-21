"""In-memory stage 5 examples, independent of Store and formal runtime.

No files are created, no task text is recorded, and identifiers are deterministic
synthetic UUIDs. Builders describe input data only; they implement no decisions.
"""
from __future__ import annotations

import copy
from dataclasses import replace
import hashlib
import json
import os
from unittest.mock import patch
from uuid import UUID


DEFAULT_RULE = {"schema": "adaptive-index-shadow/1", "cost_ratio_milli": 1500,
                "consecutive_windows": 2, "cooldown_windows": 3}
QUALITY_FIELDS = ("reachable", "conditions_preserved", "evidence_preserved",
                  "controls_preserved", "aliases_preserved")


def uid(number):
    return str(UUID(int=number))


def sha(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def scope_data(**changes):
    value = {"node_id": uid(1), "knowledge_space": uid(2), "category_id": uid(3),
             "category_revision": "a" * 64, "project_id": uid(4),
             "task_type": "diagnosis", "model_binding": "synthetic-model-a",
             "measurement_version": "characters-v1", "cost_unit": "characters",
             "data_kind": "synthetic"}
    value.update(copy.deepcopy(changes))
    return value


def rows(count, *, start=1, cost=100, fallback_count=0, complete=None, feedback="absent"):
    """All tasks stay registered, including the incomplete tail of a window."""
    complete = count if complete is None else complete
    return [{"task_id": uid(10000 + sequence), "sequence": sequence,
             "complete": offset < complete,
             "reading_cost": cost if offset < complete else None,
             "fallback": offset < fallback_count if offset < complete else None,
             "feedback": feedback}
            for offset, sequence in enumerate(range(start, start + count))]


def windows(*specifications):
    """Each spec describes one 20-member window (cost, fallback_count, etc.)."""
    result = []
    for spec in specifications:
        result.extend(rows(20, start=len(result) + 1, **spec))
    return result


def baseline_rows(*, cost=100, fallback_count=4):
    return windows(*[{"cost": cost, "fallback_count": fallback_count}] * 3)


def observation(items, *, scope=None, **checkpoints):
    from agent_knowledge.adaptive.contract import ObservationSnapshot

    values = {"knowledge_generation": "b" * 64, "control_checkpoint": "c" * 64,
              "authorization_revision": "d" * 64, "source_revision": "e" * 64}
    values.update(checkpoints)
    return ObservationSnapshot(scope=scope_data() if scope is None else copy.deepcopy(scope),
                               rows=tuple(copy.deepcopy(items)), **values)


def corrected(value, index, **changes):
    items = copy.deepcopy(list(value.rows))
    items[index].update(changes)
    return replace(value, rows=tuple(items), source_revision="f" * 64)


def quality_case(number, *, role="holdout", before_cost=100, after_cost=85,
                 before_fallback=False, after_fallback=False, **changes):
    value = {"case_id": uid(20000 + number), "role": role,
             "before_cost": before_cost, "after_cost": after_cost,
             "before_fallback": before_fallback, "after_fallback": after_fallback,
             **{field: True for field in QUALITY_FIELDS}}
    value.update(changes)
    return value


def quality_cases(count=20, **changes):
    roles = ["holdout", "rare", "exception"]
    return [quality_case(i, role=roles[i % 3], **changes) for i in range(count)]


def evidence(cases):
    # The reviewed evaluation membership excludes AFTER measurements. A real
    # improvement must not change the frozen before set or its digest.
    before = [{field: item[field] for field in
               ("case_id", "role", "before_cost", "before_fallback")}
              for item in sorted(cases, key=lambda item: item["case_id"])]
    return {"dataset_digest": sha(before), "cases": copy.deepcopy(cases)}


def block_io(test, *, filesystem=True):
    """Pure tests must not reach the filesystem, network, or child processes.

    Installed after importing the modules under test; unittest cleanup restores
    mocks only. No teardown deletes any evidence or other files.
    """
    targets = ["socket.socket", "socket.create_connection", "socket.getaddrinfo",
               "socket.gethostbyname", "socket.gethostbyname_ex", "socket.gethostbyaddr",
               "subprocess.Popen", "os.system", "os.popen",
               "multiprocessing.process.BaseProcess.start"]
    if filesystem:
        targets[:0] = ["builtins.open", "io.open", "os.open", "os.listdir", "os.scandir"]
    for name in ("startfile", "fork", "forkpty", "posix_spawn", "posix_spawnp",
                 "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve",
                 "spawnvp", "spawnvpe", "execl", "execle", "execlp", "execlpe",
                 "execv", "execve", "execvp", "execvpe"):
        if hasattr(os, name):
            targets.append("os." + name)
    # Resolve all targets before blocking file access, so mock's own lazy
    # imports cannot be mistaken for I/O performed by a pure function.
    guards = [patch(target, side_effect=AssertionError("Adaptive pure tests forbid external I/O"))
              for target in targets]
    for guard in guards:
        guard.get_original()
    for guard in guards:
        guard.start()
        test.addCleanup(guard.stop)
