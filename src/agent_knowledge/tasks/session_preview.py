"""Phase-one archive simulation for filtered synthetic claims from finished tasks.

One instance represents one project and one serial owner. The host supplies a
task alias bound to its session/branch and the current trusted version. Nothing
here grants authority, observes a real session, or reads or writes a store.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
from threading import Lock
from typing import NamedTuple

from agent_knowledge.intake.compare_claims import compare_claims


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def compare_for_archive(left: dict, right: dict) -> str:
    """Classify an authorized pair. Only identical reference sets deduplicate."""
    pair = compare_claims(left, right)
    if not left.get("project_id") or not right.get("project_id"):
        return "review"
    if left["project_id"] != right["project_id"]:
        return "different_project"
    if (left.get("claim_id") and left["claim_id"] == right.get("claim_id")
            and _json(left) != _json(right)):
        raise ValueError("claim_id_collision")
    relation = pair["content_relation"]
    if relation in ("conflict_candidate", "overlapping_conditions_conflict_candidate"):
        return "conflict"
    if pair["missing_fields"]:
        # Incomplete scope cannot rule out a contradiction. Missing evidence,
        # identity or conclusion only makes the incomplete claim review-only.
        missing = {k for item in pair["missing_fields"] for k in item["fields"]}
        if (missing <= {"conditions", "valid_time"} and pair["same_conclusion"] is False
                and relation not in ("mutually_exclusive_variants", "different_question")
                and all(left[k] == right[k] for k in ("subject_key", "question_key"))):
            return "conflict"
        return "review"
    if pair["supersedes_links"]:
        return "review"
    if relation == "exact_duplicate":
        same_refs = all(set(left[k]) == set(right[k]) for k in ("source_ids", "evidence_ids"))
        return "duplicate" if same_refs else "revision"
    return "coexist"


class _Task(NamedTuple):
    task_id: str
    source_revision: int
    cutoff: int
    authorization_revision: int
    authorized: bool


class Reference(NamedTuple):
    claim_id: str
    source_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class Decision(NamedTuple):
    claim_id: str
    action: str
    references: tuple[Reference, ...]


@dataclass(frozen=True, slots=True)
class ArchivePlan:
    task: _Task
    batch_id: str
    candidate_revision: int
    payload: str = field(repr=False)
    decisions: tuple[Decision, ...]
    digest: str


class Receipt(NamedTuple):
    batch_id: str
    candidate_revision: int
    status: str
    added: tuple[str, ...]
    decisions: tuple[Decision, ...]


def _reference(row):
    return Reference(row["claim_id"], tuple(sorted(set(row.get("source_ids") or ()))),
                     tuple(sorted(set(row.get("evidence_ids") or ()))))


def _digest(*parts):
    return sha256(_json(parts).encode("ascii")).hexdigest()


def _identifier(value):
    if type(value) is not str or not value.strip() or value != value.strip():
        raise ValueError("invalid_identifier")
    return value


class ArchiveSimulator:
    """Detached base snapshot with an in-memory overlay, including index lag."""

    def __init__(self, project_id: str, existing=()):
        self._project = _identifier(project_id)
        self._lock = Lock()
        self._tasks = {}
        self._batches = {}
        self._identities = {}
        self._records = {}
        self._disputed = set()
        self._unindexed = set()
        local = [row for row in existing if row.get("project_id") == project_id]
        rows, _ = self._rows(local)
        for decision in self._decide(rows):
            if decision.action == "review":
                raise ValueError("incomplete_snapshot")
            if decision.action == "conflict":
                self._disputed.add(decision.claim_id)
            if decision.action != "duplicate":
                self._records[decision.claim_id] = rows[decision.claim_id]
        self._identities = {key: _json(row) for key, row in rows.items()}

    def update_task(self, task_id, *, source_revision, cutoff, authorization_revision, authorized):
        """Trusted host only. Serialize revocation with simulated commits."""
        versions = (source_revision, cutoff, authorization_revision)
        if type(authorized) is not bool or any(type(n) is not int or n < 0 for n in versions):
            raise ValueError("invalid_task_version")
        task = _Task(_identifier(task_id), *versions, authorized)
        with self._lock:
            if self._tasks.get(task_id) != task:
                self._tasks[task_id] = task

    def _current(self, task_id):
        task = self._tasks.get(task_id)
        if task is None or not task.authorized:
            raise PermissionError("not_authorized")
        return task

    def _rows(self, claims):
        rows, ordered = {}, []
        for row in claims:
            compare_claims(row, row)  # Validate even the first or only candidate.
            if row.get("project_id") != self._project:
                raise ValueError("project_mismatch")
            key = _identifier(row.get("claim_id"))
            body = _json(row)
            if self._identities.get(key, body) != body or (key in rows and _json(rows[key]) != body):
                raise ValueError("claim_id_collision")
            rows[key] = json.loads(body)
            ordered.append(body)
        return rows, "[" + ",".join(ordered) + "]"

    def _decide(self, rows):
        pool = self._records.copy()
        conflicts = defaultdict(set)
        choices = {}
        for key, row in rows.items():
            hits = defaultdict(list)
            for other, previous in pool.items():
                if any(row.get(k) != previous.get(k) for k in ("subject_key", "question_key")):
                    continue
                action = compare_for_archive(row, previous)
                if action == "conflict":
                    conflicts[key].add(other)
                    conflicts[other].add(key)
                elif other in self._records or choices[other][0] == "add":
                    hits[action].append(other)
            if row.get("supersedes") or compare_for_archive(row, row) == "review":
                choices[key] = ("review", hits["review"])
            elif hits["duplicate"]:
                choices[key] = ("duplicate", hits["duplicate"])
            elif hits["revision"]:
                choices[key] = ("revision", hits["revision"])
            else:
                choices[key] = ("add", ())
            pool[key] = row

        # A later candidate can quarantine an earlier one, including a duplicate.
        decisions = []
        for key, (action, related) in choices.items():
            if key in conflicts:
                action, related = "conflict", conflicts[key]
            refs = tuple(_reference(pool[k]) for k in sorted({key, *related}))
            decisions.append(Decision(key, action, refs))
        return tuple(decisions)

    def preview(self, task_id, batch_id, claims, *, candidate_revision=1) -> ArchivePlan:
        """Freeze ordered inputs and provisional decisions without reserving a batch."""
        with self._lock:
            task = self._current(task_id)
            _identifier(batch_id)
            if type(candidate_revision) is not int or candidate_revision < 1:
                raise ValueError("invalid_candidate_revision")
            if type(claims) not in (list, tuple):
                raise ValueError("invalid_batch")
            rows, payload = self._rows(claims)
            parts = task, batch_id, candidate_revision, payload, self._decide(rows)
            return ArchivePlan(*parts, _digest(*parts))

    def simulate_commit(self, plan: ArchivePlan, *, indexed=False) -> Receipt:
        """Recheck under the owner lock. A receipt records history, never current usability."""
        with self._lock:
            task = self._current(plan.task.task_id)
            # Object identity also rejects a foreign plan or a revoke/regrant cycle.
            if task is not plan.task:
                raise ValueError("stale_plan")
            request = task, plan.batch_id, plan.candidate_revision, plan.payload
            if plan.digest != _digest(*request, plan.decisions):
                raise ValueError("changed_plan")
            if plan.batch_id in self._batches:
                original, receipt = self._batches[plan.batch_id]
                if original != request:
                    raise ValueError("idempotency_conflict")
                return receipt
            if type(indexed) is not bool:
                raise ValueError("invalid_index_state")
            rows, _ = self._rows(json.loads(plan.payload))
            decisions = self._decide(rows)
            added = tuple(d.claim_id for d in decisions if d.action == "add")
            status = "committed" if indexed else "committed_unindexed"
            receipt = Receipt(plan.batch_id, plan.candidate_revision,
                              status if added else "no_additions", added, decisions)
            for decision in decisions:
                key = decision.claim_id
                self._identities[key] = _json(rows[key])
                if decision.action in ("add", "conflict"):
                    self._records[key] = rows[key]
                if decision.action == "conflict":
                    self._disputed.update(ref.claim_id for ref in decision.references)
            if not indexed:
                self._unindexed.update(added)
            self._batches[plan.batch_id] = request, receipt
            return receipt

    def view(self, task_id) -> dict:
        """Current project IDs only. Index lag and disputes are independent."""
        with self._lock:
            self._current(task_id)
            usable = self._records.keys() - self._disputed - self._unindexed
            return {"usable": tuple(sorted(usable)), "disputed": tuple(sorted(self._disputed)),
                    "committed_unindexed": tuple(sorted(self._unindexed))}

    @property
    def _tasks(self):
        return self._versions

    @_tasks.setter
    def _tasks(self, initial):
        self._versions = _TaskVersions(initial)


class _TaskVersions(dict):
    """Check transitions inside the same critical section as the assignment."""

    def __setitem__(self, key, task):
        old = self.get(key)
        if old is not None:
            if task.authorization_revision < old.authorization_revision:
                raise ValueError("stale_authorization")
            if task.authorized:
                if not old.authorized and task.authorization_revision == old.authorization_revision:
                    raise ValueError("revoked_generation")
                if task.source_revision < old.source_revision or task.cutoff < old.cutoff:
                    raise ValueError("stale_progress")
            else:
                # Accept a current revocation even when its progress snapshot lags.
                task = task._replace(source_revision=max(task.source_revision, old.source_revision),
                                     cutoff=max(task.cutoff, old.cutoff))
        super().__setitem__(key, task)
