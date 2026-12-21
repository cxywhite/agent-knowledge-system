"""Bounded, append-only local maintenance; no scheduler, model or network.

API: ``Maintenance(service).enqueue(job_id, kind='index', payload=None)``
returns a job; ``status()`` returns jobs, limits and the rolling attempt budget;
``tick(max_jobs=1)`` returns that status plus processed/reconciled counts. Jobs
are ordered by due time, then enqueue sequence. A tick handles at most 100 jobs
and never sleeps. Index payloads must be empty. Opt-in constructor flag
``allow_semantic_review=True`` accepts data-only semantic_review payloads but
leaves them waiting_model forever; there is no installed model adapter.

All public methods require the installed owner AND its current active/write
profile. Request data cannot select identity, code, limits or adapters. IDs bind
immutable kind/payload identities (None normalizes to {}); replay is read-only.
Limits are persisted on the first enqueue and reused on restart. Explicit,
conflicting constructor limits are rejected. Defaults: 1000 retained job IDs,
3 attempts/job, 8 claims/rolling 60 seconds, 5..3600 second exponential backoff,
60 second claim lease. Completed IDs count toward capacity; nothing is pruned.

Claims/results are maintenance Store events committed while locked. Execution
runs outside that lock. Concurrent ticks share durable claims and budgets.
status is read-only; tick reconciles expired claims using the ORIGINAL job ID.
Only built-in index work has durable completion proof: an index covering the
content generation captured at enqueue (including a later cumulative index).
Without that proof a lost/expired execution becomes execution_unknown and is
never automatically re-executed. A late result may resolve its same claim.
Reconciliation also works when newer content makes the latest index stale.

Authentication failures pause the whole queue, without timed retries or an
automatic resume API. Authorization lost during execution prevents result
writes; its retained claim follows the same reconciliation rules. Exceptions
are recorded as controlled codes, never arbitrary exception messages.

Trusted constructor-only test hooks: clock() returns finite epoch seconds;
handler(job_copy) returns a JSON object. Injected work is tagged test_handler
and NEVER gets index reconciliation, even when kind='index'. A handler may
raise RetryableMaintenanceError ONLY when it knows no effect was performed.
Other generic errors are execution_unknown. Built-in writer_busy and
capacity_blocked are also safe, bounded retries. These hooks must not be
exposed as CLI/request fields. Handlers must return promptly: this synchronous
API bounds calls and storage, not arbitrary Python execution time. Leases do
not cancel running code. Clock rollback is clamped to persisted event time.
"""
from __future__ import annotations

import copy
import json
import math
import time
import uuid

from agent_knowledge.records.model import request_id
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.storage.store import ZERO


_DEFAULTS = {"max_queue": 1000, "max_attempts": 3, "budget_per_window": 8,
             "window_seconds": 60, "retry_base": 5, "retry_max": 3600,
             "lease_seconds": 60}
_STATES = {"queued", "waiting_model", "in_progress", "retry_wait", "succeeded",
           "failed", "paused_auth", "execution_unknown"}
_AUTH_ERRORS = {"unavailable", "auth_failed", "authentication_failed",
                "unauthorized", "permission_denied", "forbidden"}
_IDENTITY = ("job_id", "owner", "kind", "payload", "payload_digest", "executor",
             "target_content_generation", "created_at", "enqueue_sequence")


class RetryableMaintenanceError(KBError):
    """Trusted test handler attests that this attempt produced no effect."""

    def __init__(self):
        super().__init__("maintenance_retryable")


def _json_object(value):
    """Reject non-JSON objects before canonicalizing; return an isolated copy."""
    def validate(item, depth=0):
        if depth > 16:
            raise KBError("invalid_maintenance_payload")
        if type(item) is dict:
            if len(item) > 1024 or any(type(k) is not str for k in item):
                raise KBError("invalid_maintenance_payload")
            for child in item.values():
                validate(child, depth + 1)
        elif type(item) is list:
            if len(item) > 1024:
                raise KBError("invalid_maintenance_payload")
            for child in item:
                validate(child, depth + 1)
        elif item is not None and type(item) not in (str, bool, int, float):
            raise KBError("invalid_maintenance_payload")
    if type(value) is not dict:
        raise KBError("invalid_maintenance_payload")
    validate(value)
    try:
        raw = canonical(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise KBError("invalid_maintenance_payload") from None
    if len(raw) > 16384:
        raise KBError("maintenance_payload_limit")
    return json.loads(raw)


def _limits(values):
    result = dict(_DEFAULTS, **values)
    for key, cap in (("max_queue", 1000), ("max_attempts", 10), ("budget_per_window", 100)):
        if type(result[key]) is not int or not 1 <= result[key] <= cap:
            raise KBError("invalid_maintenance_limits")
    for key in ("window_seconds", "retry_base", "retry_max", "lease_seconds"):
        value = result[key]
        if type(value) not in (int, float) or not 1 <= value <= 86400 or not math.isfinite(value):
            raise KBError("invalid_maintenance_limits")
    if result["retry_max"] < result["retry_base"]:
        raise KBError("invalid_maintenance_limits")
    return result


class Maintenance:
    def __init__(self, service, *, clock=None, handler=None, allow_semantic_review=False,
                 max_queue=None, max_attempts=None, budget_per_window=None,
                 window_seconds=None, retry_base=None, retry_max=None, lease_seconds=None):
        if ((clock is not None and not callable(clock))
                or (handler is not None and not callable(handler))
                or type(allow_semantic_review) is not bool):
            raise KBError("invalid_maintenance_configuration")
        self.service, self.store = service, service.store
        self._clock = clock if clock is not None else time.time
        self._handler = handler
        self._semantic = allow_semantic_review
        supplied = {"max_queue": max_queue, "max_attempts": max_attempts,
                    "budget_per_window": budget_per_window, "window_seconds": window_seconds,
                    "retry_base": retry_base, "retry_max": retry_max, "lease_seconds": lease_seconds}
        self._overrides = {k: v for k, v in supplied.items() if v is not None}
        self._initial_limits = _limits(self._overrides)

    def _authorized(self):
        state = self.service._state()
        owner = self.store.initial_policy["owner"]
        if self.service.context.caller != owner or state["policy"].get("owner") != owner:
            raise KBError("unavailable")
        self.service._profile(state, "write")
        return state

    def _load(self):
        state = self._authorized()
        jobs, claims = {}, []
        limits, last_time = None, 0
        for row in state["snapshot"]["events"]:
            event = row["event"]
            if event["type"] != "maintenance":
                continue
            try:
                if event["version"] != 1 or event["action"] not in {"enqueue", "claim", "result", "reconcile"}:
                    raise ValueError()
                saved_limits = _limits(event["limits"])
                if saved_limits != event["limits"] or (limits is not None and limits != saved_limits):
                    raise ValueError()
                limits = saved_limits
                at, job = event["at"], copy.deepcopy(event["job"])
                if type(at) not in (int, float) or not math.isfinite(at) or at < last_time:
                    raise ValueError()
                last_time = at
                previous = jobs.get(job["job_id"])
                if (job["state"] not in _STATES or job["owner"] != self.store.initial_policy["owner"]
                        or type(job["attempts"]) is not int or not 0 <= job["attempts"] <= limits["max_attempts"]
                        or job["payload_digest"] != digest(canonical({"kind": job["kind"], "payload": job["payload"]}))):
                    raise ValueError()
                if event["action"] == "enqueue":
                    if previous or job["attempts"] or job["enqueue_sequence"] != row["sequence"]:
                        raise ValueError()
                elif previous is None or any(job[k] != previous[k] for k in _IDENTITY):
                    raise ValueError()
                if event["action"] == "claim":
                    if (previous["state"] not in {"queued", "retry_wait"}
                            or job["state"] != "in_progress" or job["attempts"] != previous["attempts"] + 1):
                        raise ValueError()
                    claims.append(at)
                elif previous and (job["attempts"] != previous["attempts"] or job["claim_id"] != previous["claim_id"]):
                    raise ValueError()
                job["local_ack"] = {"generation": row["commit"], "sequence": row["sequence"]}
                jobs[job["job_id"]] = job
            except (KeyError, TypeError, ValueError, KBError):
                raise KBError("integrity_error", "invalid maintenance journal") from None
        limits = limits or self._initial_limits
        if any(limits[k] != v for k, v in self._overrides.items()):
            raise KBError("maintenance_config_conflict")
        now = self._clock()
        if type(now) not in (int, float) or not 0 <= now <= 1e15 or not math.isfinite(now):
            raise KBError("invalid_maintenance_clock")
        return state, jobs, claims, limits, max(now, last_time)

    def _append(self, action, job, limits, now):
        stored = copy.deepcopy(job)
        stored.pop("local_ack", None)
        ack = self.store.append({"type": "maintenance", "version": 1, "action": action,
                                 "at": now, "limits": limits, "job": stored})
        return dict(stored, local_ack=ack)

    def enqueue(self, job_id, kind="index", payload=None):
        with self.store.locked():
            state, jobs, _, limits, now = self._load()
            request_id(job_id)
            if type(kind) is not str or kind not in {"index", "semantic_review"}:
                raise KBError("unsupported_maintenance_kind")
            payload = _json_object({} if payload is None else payload)
            identity = digest(canonical({"kind": kind, "payload": payload}))
            if job_id in jobs:
                if jobs[job_id]["payload_digest"] != identity:
                    raise KBError("idempotency_conflict")
                return copy.deepcopy(jobs[job_id])
            if kind == "semantic_review" and not self._semantic:
                raise KBError("unsupported_maintenance_kind")
            if kind == "index" and payload and self._handler is None:
                raise KBError("invalid_maintenance_payload")
            if len(jobs) >= limits["max_queue"]:
                raise KBError("capacity_blocked")
            job = {"job_id": job_id, "kind": kind, "payload": payload, "payload_digest": identity,
                   "owner": self.service.context.caller,
                   "executor": "none" if kind == "semantic_review" else "test_handler" if self._handler else "index",
                   "target_content_generation": state["content_generation"] if kind == "index" else None,
                   "created_at": now, "enqueue_sequence": state["snapshot"]["sequence"] + 1,
                   "state": "waiting_model" if kind == "semantic_review" else "queued",
                   "attempts": 0, "due_at": now, "claim_id": None, "claim_until": None,
                   "last_error": None, "result": None}
            return self._append("enqueue", job, limits, now)

    @staticmethod
    def _budget(claims, limits, now):
        active = [at for at in claims if at > now - limits["window_seconds"]]
        remaining = max(0, limits["budget_per_window"] - len(active))
        return {"used": len(active), "remaining": remaining,
                "next_available_at": active[0] + limits["window_seconds"] if not remaining else now}

    def _status(self, loaded):
        state, jobs, claims, limits, now = loaded
        ordered = sorted(jobs.values(), key=lambda job: job["enqueue_sequence"])
        counts = {name: sum(job["state"] == name for job in ordered) for name in sorted(_STATES)}
        return {"jobs": copy.deepcopy(ordered), "counts": counts, "limits": dict(limits),
                "budget": self._budget(claims, limits, now), "paused": bool(counts["paused_auth"]),
                "pause_reason": "authentication_failed" if counts["paused_auth"] else None,
                "generation": state["snapshot"]["generation"], "network_enabled": False,
                "model_enabled": False, "runnable_kinds": ["index"]}

    def status(self):
        with self.store.locked():
            return self._status(self._load())

    @staticmethod
    def _index_proof(state, job):
        if job["executor"] != "index":
            return None
        positions = {ZERO: 0}
        for row in state["snapshot"]["events"]:
            if row["event"]["type"] == "entries":
                positions[row["commit"]] = row["sequence"]
        target = positions.get(job["target_content_generation"])
        indexed = positions.get(state["index_content_generation"])
        if target is not None and indexed is not None and indexed >= target:
            return {"searchable_generation": state["index_generation"],
                    "content_generation": job["target_content_generation"]}
        return None

    def _retry(self, job, limits, now, code):
        job["last_error"] = code
        if job["attempts"] >= limits["max_attempts"]:
            job["state"] = "failed"
        else:
            job["state"] = "retry_wait"
            job["due_at"] = now + min(limits["retry_max"], limits["retry_base"] * 2 ** (job["attempts"] - 1))

    def _finish(self, claim, result, error):
        with self.store.locked():
            state, jobs, _, limits, now = self._load()
            job = jobs[claim["job_id"]]
            if job["claim_id"] != claim["claim_id"] or job["state"] not in {"in_progress", "execution_unknown"}:
                return
            if error is None:
                proof = self._index_proof(state, job) if job["executor"] == "index" else result
                if proof is None:
                    job.update(state="execution_unknown", last_error="index_completion_unconfirmed")
                else:
                    job.update(state="succeeded", result=proof, last_error=None)
            elif isinstance(error, KBError) and error.code in _AUTH_ERRORS:
                job.update(state="paused_auth", last_error="authentication_failed")
            elif (isinstance(error, RetryableMaintenanceError)
                  or (job["executor"] == "index" and isinstance(error, KBError)
                      and error.code in {"writer_busy", "capacity_blocked"})):
                self._retry(job, limits, now, "maintenance_retryable")
            else:
                job.update(state="execution_unknown", last_error="execution_unknown")
            self._append("result", job, limits, now)

    def tick(self, max_jobs=1):
        processed = reconciled = 0
        with self.store.locked():
            loaded = self._load()
            if type(max_jobs) is not int or not 0 <= max_jobs <= 100:
                raise KBError("invalid_maintenance_batch")
        for _ in range(max_jobs):
            with self.store.locked():
                loaded = self._load()
                state, jobs, claims, limits, now = loaded
                if any(job["state"] == "paused_auth" for job in jobs.values()):
                    break
                # Recovery consumes this tick's bound but never an execution
                # attempt. Unproven unknown jobs are left alone, not polled.
                recovery = []
                for job in jobs.values():
                    expired = job["state"] == "in_progress" and job["claim_until"] <= now
                    proof = self._index_proof(state, job) if expired or job["state"] == "execution_unknown" else None
                    if expired or (job["state"] == "execution_unknown" and proof is not None):
                        recovery.append((job, proof))
                if recovery:
                    job, proof = min(recovery, key=lambda item: item[0]["enqueue_sequence"])
                    job.update(state="succeeded" if proof is not None else "execution_unknown",
                               result=proof, last_error=None if proof is not None else "execution_unknown")
                    self._append("reconcile", job, limits, now)
                    reconciled += 1
                    continue
                if not self._budget(claims, limits, now)["remaining"]:
                    break
                due = [job for job in jobs.values() if job["state"] in {"queued", "retry_wait"} and job["due_at"] <= now]
                if not due:
                    break
                job = min(due, key=lambda item: (item["due_at"], item["enqueue_sequence"]))
                if job["executor"] == "test_handler" and self._handler is None:
                    job.update(state="execution_unknown", last_error="test_handler_unavailable")
                    self._append("reconcile", job, limits, now)
                    reconciled += 1
                    continue
                job.update(state="in_progress", attempts=job["attempts"] + 1,
                           claim_id=uuid.uuid4().hex, claim_until=now + limits["lease_seconds"], last_error=None)
                claim = self._append("claim", job, limits, now)
            # No handler, including reindex (which locks internally), runs in
            # the claim transaction. BaseException deliberately leaves a claim.
            result = error = None
            try:
                if claim["executor"] == "index":
                    result = self.service.reindex()
                else:
                    result = _json_object(self._handler(copy.deepcopy(claim)))
            except Exception as caught:
                error = caught
            self._finish(claim, result, error)
            processed += 1
        with self.store.locked():
            return dict(self._status(self._load()), processed=processed, reconciled=reconciled)
