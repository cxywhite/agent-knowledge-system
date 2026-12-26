"""Query-free capability preflight for a trusted local reader binding.

Readers share a read-only lock on the same byte range that writers lock exclusively.
Actual capability is reported after acquiring that lock on the current store. This probe neither repairs storage nor grants access. A successful
probe is a point-in-time check; normal reads must still acquire the lock and
check the current policy. Store construction failures use the same safe result.
"""
from __future__ import annotations

from pathlib import Path

from agent_knowledge.records.service import Service
from agent_knowledge.search.index import _check_version
from agent_knowledge.storage.safeio import KBError
from agent_knowledge.storage.store import Store


_LOCK_ERRORS = frozenset({
    "lock_access_denied", "lock_unavailable", "writer_busy", "writer_reentry",
})
_ACTIONS = {
    "identity": "owner_check_binding",
    "lock": "owner_check_lock",
    "snapshot": "owner_check_store",
    "permission": "owner_check_authorization",
    "index": "owner_check_index",
}


def _result(checks, stage, state, next_action, read_only):
    # Every wire value is a local constant; never serialize exceptions or state.
    return {
        "schema": "reader-health/1",
        "state": state,
        "stage": stage,
        "checks": checks,
        "lock_mode": "read_only" if read_only else "read_write",
        "read_only_filesystem_supported": bool(read_only and checks["lock"] == "passed"),
        "next_action": next_action,
    }


def _failure(checks, stage, error, read_only):
    state = "unavailable"
    action = None
    if isinstance(error, KBError):
        # Details and unknown codes can contain private data.
        code = error.code
        if type(code) is str and code in _LOCK_ERRORS:
            stage = "lock"
            state = code
            if code == "writer_busy":
                action = "wait_for_writer"
            elif code == "lock_access_denied":
                action = "owner_check_access"
        elif code == "storage_identity_mismatch":
            stage = "identity"
        elif stage == "index" and code == "incomplete":
            state = "incomplete"
    elif isinstance(error, PermissionError):
        state = "access_denied"
        action = "owner_check_access"
    checks[stage] = "failed"
    return _result(checks, stage, state, action or _ACTIONS[stage], read_only)


def reader_health(root: Service | str | Path) -> dict:
    """Check identity, the real lock, snapshot, profile and index without a query.

    Checks are passed, failed or not_checked. State is ready, incomplete,
    access_denied, unavailable or an allowlisted lock error. Stage names the
    failed check, or complete after successful lock release. Next actions are
    fixed hints for the caller; this function performs no remediation or retry.
    Index checks load existing segments, check their supported version and
    require current coverage; they do not run a search or rebuild an index.
    Only in-memory reader caches may change. No counts or record data escape.
    The trusted adapter supplies an absolute root or an already-bound Service;
    never take a path from query data. Construction is inside the safe boundary.
    """
    checks = {name: "not_checked" for name in _ACTIONS}
    stage = "identity"
    read_only = True
    try:
        if type(root) is Service:
            service = root
            read_only = service.store.read_only
        elif isinstance(root, (str, Path)):
            path = Path(root)
            if not path.is_absolute():
                raise KBError("unavailable")
            service = Service(Store(path, read_only=True))
        else:
            raise KBError("unavailable")
        if type(service.store) is not Store:
            raise KBError("unavailable")
        service.store._verify_identity()
        checks["identity"] = "passed"

        stage = "lock"
        with service.store.locked():
            checks["lock"] = "passed"
            try:
                stage = "snapshot"
                state = service._state()
                checks["snapshot"] = "passed"

                stage = "permission"
                service._profile(state)
                checks["permission"] = "passed"

                stage = "index"
                # Match the reader's authorization-before-coverage ordering.
                if state["snapshot"]["incomplete"]:
                    raise KBError("incomplete")
                for segment in state["segments"]:
                    _check_version(service._segment(segment["ref"]))
                if (not state["segments"] or state["index_generation"] is None
                        or state["index_content_generation"] != state["content_generation"]):
                    raise KBError("incomplete")
                checks["index"] = "passed"
                result = _result(checks, "complete", "ready", "use_reader", read_only)
            except Exception as error:
                # Sanitize while still holding the lock, then leave normally.
                result = _failure(checks, stage, error, read_only)
            # This also covers release failures following a failed inner check.
            stage = "lock"
        return result
    except Exception as error:
        # Like the reader entry, this output boundary fails closed. No exception
        # text, paths, caller/model names, queries or stored content are returned.
        return _failure(checks, stage, error, read_only)
