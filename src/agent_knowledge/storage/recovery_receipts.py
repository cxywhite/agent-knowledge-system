"""Owner-only recovery receipts for the local, trusted Service adapter.

Public API: RecoveryReceipts(service).create(backup_id, target: Path) -> dict;
RecoveryReceipts(service).status(backup_id=None, verify=False) -> dict.
Trusted integration: summary(state) -> dict | None reuses a Service state,
performs no I/O, and omits the target from the last confirmation summary.
Neither method accepts a receipt or caller identity from request data. Call these
outside Store.locked(): portable.export_recovery acquires its own writer lock.

Only create appends events, all with type='backup_receipt'. An intent permanently
binds its ID and canonical target, even if export never starts. Repeating create
only reconciles that target; it never exports again. A partial/absent target needs
both a new explicit ID and a new target. status is read-only; without an ID it
selects the last confirmation, falling back to the last intent.

Result states: not_recorded, pending, awaiting_confirmation, incomplete,
confirmed, stale, verified_current, verified_stale, missing, changed. confirmed_at
is historical, current_content_covered compares the package checkpoint to the
current event chain (ignoring only receipt housekeeping), and verified_current
requires a confirmation plus successful byte verification on this call. All
packages are same-host-copy, independent_backup=False. Verification is bounded
by portable's existing limits. No status call refreshes confirmed_at.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import os
from pathlib import Path

from agent_knowledge.storage import portable
from agent_knowledge.records.model import request_id
from agent_knowledge.storage.safeio import KBError, check_local, safe_path


def _now():
    return datetime.now(timezone.utc).isoformat()


def _canonical_target(target):
    # Check before normalizing so a link followed by '..' cannot hide the link.
    path = check_local(Path(target), must_exist=False)
    path = check_local(Path(os.path.normpath(str(path))), must_exist=False)
    if path == Path(path.anchor):
        raise KBError("unsafe_path")
    check_local(path.parent)
    if not path.parent.is_dir():
        raise KBError("unsafe_path")
    safe_path(path.parent, path.name)
    # Windows path identity is case-insensitive, including absent final leaves.
    return Path(os.path.normcase(str(path)))


class RecoveryReceipts:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    def _authorized_state(self, state=None):
        if state is None:
            state = self.service._state()
        self.service._authorize_full_export(state)
        return state

    def _history(self, state):
        attempts, targets = {}, set()
        for row in state["snapshot"]["events"]:
            event = row["event"]
            if event["type"] != "backup_receipt":
                continue
            backup_id = event.get("backup_id")
            try:
                request_id(backup_id)
            except KBError:
                raise KBError("integrity_error", "invalid backup receipt") from None
            if (event.get("format") != 1
                    or event.get("storage_id") != self.store.identity["storage_id"]
                    or event.get("caller") != self.store.initial_policy["owner"]
                    or not isinstance(event.get("target"), str)):
                raise KBError("integrity_error", "invalid backup receipt")
            if event.get("phase") == "intent":
                if (backup_id in attempts or event["target"] in targets
                        or not isinstance(event.get("requested_at"), str)):
                    raise KBError("integrity_error", "duplicate backup intent")
                attempts[backup_id] = {"intent": row, "confirmation": None}
                targets.add(event["target"])
            elif event.get("phase") == "confirmed":
                attempt = attempts.get(backup_id)
                if (not attempt or attempt["confirmation"] is not None
                        or event["target"] != attempt["intent"]["event"]["target"]
                        or event.get("intent_commit") != attempt["intent"]["commit"]
                        or not isinstance(event.get("confirmed_at"), str)
                        or not isinstance(event.get("manifest_digest"), str)
                        or event.get("backup_type") != "same-host-copy"):
                    raise KBError("integrity_error", "unbound backup confirmation")
                self._check_checkpoint(state, attempt, event)
                if event["checkpoint"]["sequence"] >= row["sequence"]:
                    raise KBError("integrity_error", "invalid confirmation sequence")
                attempt["confirmation"] = row
            else:
                raise KBError("integrity_error", "unknown backup receipt phase")
        return attempts

    def _check_checkpoint(self, state, attempt, verified):
        checkpoint = verified.get("checkpoint")
        rows = state["snapshot"]["events"]
        if (verified.get("storage_id") != self.store.identity["storage_id"]
                or not isinstance(checkpoint, dict)
                or type(checkpoint.get("sequence")) is not int
                or not attempt["intent"]["sequence"] <= checkpoint["sequence"] <= len(rows)
                or rows[checkpoint["sequence"] - 1]["commit"] != checkpoint.get("generation")):
            raise KBError("backup_mismatch", "package does not contain the original source intent")

    def _verify(self, state, attempt):
        intent = attempt["intent"]["event"]
        target = _canonical_target(Path(intent["target"]))
        if str(target) != intent["target"]:
            raise KBError("backup_mismatch", "target identity changed")
        verified = portable.verify_recovery(target)
        self._check_checkpoint(state, attempt, verified)
        confirmation = attempt["confirmation"]
        if confirmation:
            event = confirmation["event"]
            if any(verified[key] != event[key] for key in
                   ("storage_id", "checkpoint", "manifest_digest", "backup_type")):
                raise KBError("backup_mismatch", "confirmed package changed")
        return verified

    def _view(self, state, backup_id, attempt, *, verify=False, verified=None):
        result = {"backup_id": backup_id, "state": "not_recorded",
                  "backup_type": "same-host-copy", "independent_backup": False,
                  "confirmed_at": None, "checkpoint": None, "manifest_digest": None,
                  "current_content_covered": False, "verified": False,
                  "verified_current": False, "verification": "not_requested",
                  "requires_new_backup_id_target": False}
        if attempt is None:
            return result
        intent = attempt["intent"]["event"]
        result.update(target=intent["target"], storage_id=intent["storage_id"],
                      requested_at=intent["requested_at"], state="pending")
        confirmation = attempt["confirmation"]
        if confirmation:
            event = confirmation["event"]
            for key in ("checkpoint", "manifest_digest", "confirmed_at"):
                result[key] = copy.deepcopy(event[key])
            result["receipt_sequence"] = confirmation["sequence"]
            result["current_content_covered"] = self._covered(state, event["checkpoint"])
            result["state"] = "confirmed" if result["current_content_covered"] else "stale"
        if verify:
            try:
                verified = verified if verified is not None else self._verify(state, attempt)
            except (KBError, OSError) as error:
                return self._failed_verification(result, confirmation, error)
            result.update(verified=True, verification="verified")
            if confirmation:
                result["verified_current"] = result["current_content_covered"]
                result["state"] = "verified_current" if result["verified_current"] else "verified_stale"
            else:
                result["state"] = "awaiting_confirmation"
        return result

    @staticmethod
    def _failed_verification(result, confirmation, error):
        code = error.code if isinstance(error, KBError) else "io_error"
        result["verification_error"] = code
        if confirmation:
            result["state"] = "missing" if code in {"missing_path", "missing_object"} else "changed"
        else:
            result["state"] = "incomplete"
            result["requires_new_backup_id_target"] = True
        result["verification"] = result["state"]
        return result

    @staticmethod
    def _covered(state, checkpoint):
        return not any(row["event"]["type"] != "backup_receipt"
                       for row in state["snapshot"]["events"]
                       if row["sequence"] > checkpoint["sequence"])

    def create(self, backup_id, target: Path) -> dict:
        """Export once, or reconcile the exact original ID/target after lost ack.

        New requests reject existing targets with target_exists; ID/target reuse
        with another binding raises idempotency_conflict. Initial export failures
        propagate, retaining intent and any partial files. Reconciliation returns
        incomplete rather than writing to an absent/partial target. A confirmed
        retry re-verifies bytes without appending or refreshing confirmed_at.
        """
        request_id(backup_id)
        with self.store.locked():
            state = self._authorized_state()
            target = _canonical_target(target)
            source = _canonical_target(self.store.root)
            if target == source or target.is_relative_to(source) or source.is_relative_to(target):
                raise KBError("unsafe_path", "source and target must be disjoint")
            attempts = self._history(state)
            attempt = attempts.get(backup_id)
            if attempt and attempt["intent"]["event"]["target"] != str(target):
                raise KBError("idempotency_conflict")
            if not attempt and any(a["intent"]["event"]["target"] == str(target) for a in attempts.values()):
                raise KBError("idempotency_conflict")
            if attempt:
                return self._reconcile(state, backup_id, attempt)
            if target.exists():
                raise KBError("target_exists", "existing packages cannot be adopted")
            self.store.append({"type": "backup_receipt", "format": 1, "phase": "intent",
                               "backup_id": backup_id, "target": str(target),
                               "storage_id": self.store.identity["storage_id"],
                               "caller": self.service.context.caller, "requested_at": _now()})

        # No Store lock is held here. The exporter owns its lock, and its return
        # value is not accepted as a receipt: verify the actual target below.
        portable.export_recovery(self.store.root, target, context=self.service.context)
        with self.store.locked():
            state = self._authorized_state()
            attempt = self._history(state)[backup_id]
            return self._reconcile(state, backup_id, attempt)

    def _reconcile(self, state, backup_id, attempt):
        if attempt["confirmation"]:
            return self._view(state, backup_id, attempt, verify=True)
        try:
            verified = self._verify(state, attempt)
        except (KBError, OSError) as error:
            return self._failed_verification(self._view(state, backup_id, attempt), None, error)
        intent = attempt["intent"]["event"]
        event = {key: intent[key] for key in
                 ("type", "format", "backup_id", "target", "storage_id", "caller")}
        event.update(phase="confirmed", intent_commit=attempt["intent"]["commit"],
                     confirmed_at=_now(), checkpoint=verified["checkpoint"],
                     manifest_digest=verified["manifest_digest"], backup_type=verified["backup_type"])
        self.store.append(event)
        state = self._authorized_state()
        attempt = self._history(state)[backup_id]
        return self._view(state, backup_id, attempt, verify=True, verified=verified)

    def summary(self, state) -> dict | None:
        """Trusted Service.status/_enrich_ack helper using their exact state.

        No snapshot, lock, package read, or write is performed. Unavailable
        authority and absence of a confirmation return None. A returned summary
        is historical (verified=False); target paths are excluded. Receipt-chain
        integrity errors still propagate. Request JSON must never supply state.
        """
        try:
            self._authorized_state(state)
        except KBError as error:
            if error.code == "unavailable":
                return None
            raise
        confirmations = [a for a in self._history(state).values() if a["confirmation"]]
        if not confirmations:
            return None
        selected = max(confirmations, key=lambda a: a["confirmation"]["sequence"])
        backup_id = selected["intent"]["event"]["backup_id"]
        result = self._view(state, backup_id, selected)
        return {key: value for key, value in result.items() if key != "target"}

    def status(self, backup_id=None, verify=False) -> dict:
        """Read the last durable confirmation and coverage; optionally check bytes.

        verify=True never exports, confirms an intent, or updates confirmation
        time. awaiting_confirmation can be reconciled with create(original_id,
        original_target). missing/changed retain historical confirmation fields.
        Both methods require the current owner with active export and full scope.
        """
        if backup_id is not None:
            request_id(backup_id)
        if type(verify) is not bool:
            raise KBError("invalid_request")
        with self.store.locked():
            state = self._authorized_state()
            attempts = self._history(state)
            if backup_id is None and attempts:
                confirmed = [a for a in attempts.values() if a["confirmation"]]
                selected = (max(confirmed, key=lambda a: a["confirmation"]["sequence"])
                            if confirmed else next(reversed(attempts.values())))
                backup_id = selected["intent"]["event"]["backup_id"]
            return self._view(state, backup_id, attempts.get(backup_id), verify=verify)
