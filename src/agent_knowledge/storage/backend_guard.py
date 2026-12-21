"""I06/I07 offline, simulated backend worker boundary (standard library only).

BackendGuard is an in-memory state machine, independent of Service and Store.
It neither opens backend paths nor starts workers, services or timers. There is
no real backend, command dispatch, callable payload, durable acknowledgement or
restart recovery here. The caller retains its durable local candidates. Losing
this model must never be treated as permission to retry an external operation.

Trusted installed code constructs StorageIdentity and Limits. enqueue(id, bytes)
only queues opaque data against that binding; it cannot select a source, epoch,
probe or executor. All adapter hooks start with ``_`` and are INTERNAL Python
APIs, never CLI/JSON methods. _run_one(probe, executor) is a synchronous worker
entry: it reserves a slot BEFORE probe.observe(binding), checks identity and
epoch, then calls executor.write(WorkItem). Both hooks may block; neither runs
under the state lock. They must be trusted, synthetic implementations. A process
adapter could exchange these fixed data messages but is deliberately not enabled.

    queued -> in_flight (probe -> write) -> completion_pending -> reconcile
                       |                                         |
                       +-> in_flight_unknown                     +-> completed
                             slot stays held                         / failed
                             until explicit _complete             / quarantined

expire(now) ends the modeled application wait, not I/O. No cancellation, retry,
replacement worker or slot release follows a timeout. _complete(ticket, result)
is a trusted report that the original worker has STOPPED, including after an
exception; an unconfirmed worker keeps its slot. Unknown effects still require
_resolve(original_id, result) after worker completion, then reconcile(id).
Neither reconciliation nor status probes storage. Results from a previous epoch,
source, or locally observed identity failure stay quarantined. A same-name root
is just an opaque label: mounted evidence and ALL identity fields must match.
_set_binding requires a strictly newer epoch and never retargets queued payloads.

Every admission reserves queue count/bytes until a reconciled terminal outcome.
Those totals include in-flight, unknown and quarantined items. History has a
separate count/byte budget, including worst-case result space. Active I/O bytes
and worker slots remain reserved until _complete. Since every live worker could
block, concurrency is min(max_workers, max_blocked_workers); timeout cannot
overshoot the blocked cap. Probe refusals return to the local queue; explicit
dispatch attempts are bounded and there is no automatic retry. Completed history
is retained, so eventual capacity_blocked is intentional in this finite model.

Identity acceptance is a simulated atomic boundary. A future real adapter needs
actual mount evidence and backend-enforced fencing at the write itself; a path
check followed by an ordinary filesystem write does not provide that property.
All returned evidence is labeled simulated and real_backend_enabled is false.
Run: python -X utf8 -B -m unittest discover -s tests -p test_backend_guard.py -v
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import re
import threading
import time
from typing import Protocol

from agent_knowledge.storage.safeio import KBError, digest


def _require(condition, code):
    if not condition:
        raise KBError(code)


def _name(value):
    _require(type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value),
             "invalid_backend_name")


def _time(value):
    _require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
             "invalid_backend_time")
    return value


@dataclass(frozen=True)
class StorageIdentity:
    """Trusted opaque registration, not a filesystem path or user claim."""

    storage_id: str
    source_id: str
    root_id: str
    epoch: int

    def __post_init__(self):
        for value in (self.storage_id, self.source_id, self.root_id):
            _name(value)
        _require(type(self.epoch) is int and 0 < self.epoch < 2**63, "invalid_backend_epoch")


@dataclass(frozen=True)
class MountEvidence:
    mounted: bool
    identity: StorageIdentity | None

    def __post_init__(self):
        _require(type(self.mounted) is bool and
                 (self.identity is None or type(self.identity) is StorageIdentity),
                 "invalid_mount_evidence")


@dataclass(frozen=True)
class Limits:
    max_queue_count: int = 64
    max_queue_bytes: int = 1024 * 1024
    max_workers: int = 2
    max_blocked_workers: int = 2
    max_in_flight_bytes: int = 128 * 1024
    max_records: int = 256
    max_retained_bytes: int = 4 * 1024 * 1024
    max_result_bytes: int = 16 * 1024
    max_attempts: int = 3
    wait_timeout: float = 5.0

    def __post_init__(self):
        for key, value in asdict(self).items():
            if key != "wait_timeout":
                _require(type(value) is int and 0 < value <= 2**31, "invalid_backend_limit")
        _require(_time(self.wait_timeout) > 0, "invalid_backend_limit")


@dataclass(frozen=True)
class WorkTicket:
    operation_id: str
    attempt: int
    identity: StorageIdentity
    fence: int


@dataclass(frozen=True)
class WorkItem:
    ticket: WorkTicket
    payload: bytes


@dataclass(frozen=True)
class Completion:
    """Trusted original-worker report, not a receipt supplied in request data."""

    identity: StorageIdentity
    outcome: str  # committed / not_written / unknown
    payload: bytes = b""

    def __post_init__(self):
        _require(type(self.identity) is StorageIdentity and
                 self.outcome in ("committed", "not_written", "unknown") and
                 type(self.payload) is bytes, "invalid_backend_completion")
        _require(self.outcome == "committed" or not self.payload, "invalid_backend_completion")


class _Probe(Protocol):
    def observe(self, identity: StorageIdentity) -> MountEvidence: ...


class _Executor(Protocol):
    def write(self, item: WorkItem) -> Completion: ...


@dataclass
class _Request:
    identity: StorageIdentity
    payload: bytes
    payload_digest: str
    state: str = "queued"
    reason: str | None = None
    attempts: int = 0
    ticket: WorkTicket | None = None
    deadline: float | None = None
    phase: str = "queued"
    completion: Completion | None = None


class BackendGuard:
    """Finite local model. Public methods accept data, never executable hooks."""

    def __init__(self, identity: StorageIdentity, limits: Limits | None = None):
        _require(type(identity) is StorageIdentity, "invalid_backend_identity")
        _require(limits is None or type(limits) is Limits, "invalid_backend_limit")
        self._identity = identity
        self._limits = limits or Limits()
        self._lock = threading.RLock()
        self._requests: dict[str, _Request] = {}
        self._slots: dict[str, WorkTicket] = {}
        self._fence = 0
        self._observed: MountEvidence | None = None
        self._pending_count = self._pending_bytes = self._retained_bytes = 0
        self._in_flight_bytes = self._dispatches = 0
        self._last_time = 0.0

    def _now(self, now):
        now = _time(time.monotonic() if now is None else now)
        _require(now >= self._last_time, "backend_clock_regression")
        self._last_time = now
        return now

    def _request(self, operation_id):
        _name(operation_id)
        _require(operation_id in self._requests, "unknown_backend_operation")
        return self._requests[operation_id]

    def _current(self, row):
        return (row.identity == self._identity and row.ticket is not None and
                row.ticket.fence == self._fence and
                self._observed == MountEvidence(True, self._identity))

    def _view(self, operation_id, row):
        return {"operation_id": operation_id, "state": row.state, "reason": row.reason,
                "identity": asdict(row.identity), "attempts": row.attempts,
                "phase": row.phase, "payload_bytes": len(row.payload),
                "payload_digest": row.payload_digest, "deadline": row.deadline,
                "slot_held": operation_id in self._slots,
                "outcome": row.completion.outcome if row.completion else None,
                "result_active": row.state == "completed" and self._current(row),
                "local_ack": None, "evidence": "simulated", "real_backend_enabled": False}

    def enqueue(self, operation_id: str, payload: bytes) -> dict:
        """Retain a bounded local candidate, without probing or dispatching it."""
        _name(operation_id)
        _require(type(payload) is bytes, "invalid_backend_payload")
        with self._lock:
            if operation_id in self._requests:
                row = self._requests[operation_id]
                _require(row.payload == payload, "idempotency_conflict")
                return self._view(operation_id, row)
            limits = self._limits
            size = len(payload)
            reserved = size + limits.max_result_bytes
            _require(size <= limits.max_in_flight_bytes and
                     self._pending_count < limits.max_queue_count and
                     self._pending_bytes + size <= limits.max_queue_bytes and
                     len(self._requests) < limits.max_records and
                     self._retained_bytes + reserved <= limits.max_retained_bytes,
                     "capacity_blocked")
            row = _Request(self._identity, payload, digest(payload))
            self._requests[operation_id] = row
            self._pending_count += 1
            self._pending_bytes += size
            self._retained_bytes += reserved
            return self._view(operation_id, row)

    def status(self, operation_id: str | None = None) -> dict:
        """Local state only: never poll a future, join a worker or inspect paths."""
        with self._lock:
            if operation_id is not None:
                return self._view(operation_id, self._request(operation_id))
            return {"evidence": "simulated", "real_backend_enabled": False,
                    "identity": asdict(self._identity), "fence": self._fence,
                    "mount_verified": self._observed == MountEvidence(True, self._identity),
                    "queue_count": self._pending_count, "queue_bytes": self._pending_bytes,
                    "retained_count": len(self._requests), "retained_reserved_bytes": self._retained_bytes,
                    "active_workers": len(self._slots), "in_flight_bytes": self._in_flight_bytes,
                    "blocked_workers": sum(self._requests[oid].state == "in_flight_unknown"
                                           for oid in self._slots),
                    "dispatches": self._dispatches, "limits": asdict(self._limits),
                    "operations": {oid: self._view(oid, row) for oid, row in self._requests.items()}}

    def _claim(self, now=None) -> WorkTicket | None:
        """Reserve potential blocked capacity before any probe or executor call."""
        with self._lock:
            now = self._now(now)
            limits = self._limits
            if len(self._slots) >= min(limits.max_workers, limits.max_blocked_workers):
                return None
            for oid, row in self._requests.items():
                if row.state != "queued":
                    continue
                if row.identity != self._identity:
                    row.reason = "stale_epoch"
                    continue
                if row.attempts >= limits.max_attempts:
                    row.reason = "attempt_limit"
                    continue
                if self._in_flight_bytes + len(row.payload) > limits.max_in_flight_bytes:
                    continue
                row.attempts += 1
                row.ticket = WorkTicket(oid, row.attempts, row.identity, self._fence)
                row.state, row.phase, row.reason = "in_flight", "probe", None
                row.deadline = now + limits.wait_timeout
                self._slots[oid] = row.ticket
                self._in_flight_bytes += len(row.payload)
                self._dispatches += 1
                return row.ticket
            return None

    def _live(self, ticket):
        _require(type(ticket) is WorkTicket, "invalid_backend_ticket")
        row = self._request(ticket.operation_id)
        _require(self._slots.get(ticket.operation_id) == ticket and row.ticket == ticket,
                 "stale_backend_ticket")
        return row

    def _release(self, ticket, row):
        self._slots.pop(ticket.operation_id)
        self._in_flight_bytes -= len(row.payload)
        row.deadline = None

    def _authorize(self, ticket: WorkTicket, evidence: MountEvidence) -> WorkItem | None:
        """Consume a probe result; only exact current identity can reach write."""
        with self._lock:
            row = self._live(ticket)
            _require(row.phase == "probe", "invalid_backend_phase")
            reason = None
            if ticket.identity != self._identity or ticket.fence != self._fence:
                reason = "stale_epoch"
            elif type(evidence) is not MountEvidence:
                reason = "invalid_mount_evidence"
            elif not evidence.mounted:
                reason = "missing_mount"
            elif evidence.identity != self._identity:
                reason = "storage_identity_mismatch"
            if reason in {"invalid_mount_evidence", "missing_mount", "storage_identity_mismatch"}:
                self._observed = None
                self._fence += 1
            elif reason is None:
                self._observed = evidence
                if row.state == "in_flight_unknown":
                    reason = "wait_expired_before_write"
            if reason:
                self._release(ticket, row)  # probe ended; no write was submitted
                row.state, row.phase, row.reason = "queued", "queued", reason
                return None
            row.phase = "write"
            return WorkItem(ticket, row.payload)

    def expire(self, now=None) -> dict:
        """Mark elapsed application waits; do not free resources or cancel I/O."""
        with self._lock:
            now = self._now(now)
            for oid in self._slots:
                row = self._requests[oid]
                if row.state == "in_flight" and now >= row.deadline:
                    row.state, row.reason = "in_flight_unknown", "wait_timeout"
            return self.status()

    def _complete(self, ticket: WorkTicket, result: Completion) -> dict:
        """Original worker has stopped. A timeout alone cannot call this hook."""
        _require(type(result) is Completion and len(result.payload) <= self._limits.max_result_bytes,
                 "invalid_backend_completion")
        with self._lock:
            row = self._request(ticket.operation_id)
            if ticket.operation_id not in self._slots:
                _require(row.ticket == ticket and row.completion == result, "stale_backend_ticket")
                return self._view(ticket.operation_id, row)
            row = self._live(ticket)
            _require(row.phase == "write" or result.outcome == "not_written", "invalid_backend_phase")
            self._release(ticket, row)
            row.completion = result
            row.state = "in_flight_unknown" if result.outcome == "unknown" else "completion_pending"
            row.phase, row.reason = "stopped", "reconcile_required"
            return self._view(ticket.operation_id, row)

    def _resolve(self, operation_id: str, result: Completion) -> dict:
        """Trusted original-outcome evidence, only AFTER the worker has stopped."""
        _require(type(result) is Completion and result.outcome != "unknown" and
                 len(result.payload) <= self._limits.max_result_bytes, "invalid_backend_completion")
        with self._lock:
            row = self._request(operation_id)
            _require(operation_id not in self._slots, "backend_worker_still_live")
            _require(row.completion is not None and row.completion.outcome == "unknown",
                     "backend_resolution_not_required")
            row.completion = result
            row.state, row.reason = "completion_pending", "reconcile_required"
            return self._view(operation_id, row)

    def reconcile(self, operation_id: str) -> dict:
        """Activate only a stopped worker's exact current-source completion."""
        with self._lock:
            row = self._request(operation_id)
            if row.state != "completion_pending":
                return self._view(operation_id, row)
            if not self._current(row) or row.completion.identity != row.identity:
                row.state, row.reason = "quarantined", "stale_source_result"
            else:
                row.state = "completed" if row.completion.outcome == "committed" else "failed"
                row.reason = None
                self._pending_count -= 1
                self._pending_bytes -= len(row.payload)
            return self._view(operation_id, row)

    def active_result(self, operation_id: str) -> bytes | None:
        """A previously accepted result is hidden after any observed fencing change."""
        with self._lock:
            row = self._request(operation_id)
            if row.state == "completed" and self._current(row):
                return row.completion.payload
            return None

    def _set_binding(self, identity: StorageIdentity) -> None:
        """Trusted maintenance only; old queued and in-flight bindings are retained."""
        _require(type(identity) is StorageIdentity, "invalid_backend_identity")
        with self._lock:
            _require(identity.epoch > self._identity.epoch, "stale_epoch")
            self._identity = identity
            self._fence += 1
            self._observed = None

    def _run_one(self, probe: _Probe, executor: _Executor, *, now=None) -> dict | None:
        """Internal synthetic worker entry. Caller owns its thread/process lifetime."""
        ticket = self._claim(now)
        if ticket is None:
            return None
        try:
            evidence = probe.observe(ticket.identity)
            work = self._authorize(ticket, evidence)
            if work is not None:
                self._complete(ticket, executor.write(work))
        except Exception:
            # An adapter exception does not prove that a delegated worker ended.
            # Preserve its slot, avoid exposing arbitrary exception/private text.
            with self._lock:
                if self._slots.get(ticket.operation_id) == ticket:
                    row = self._requests[ticket.operation_id]
                    row.state, row.reason = "in_flight_unknown", "worker_outcome_unknown"
        return self.status(ticket.operation_id)
