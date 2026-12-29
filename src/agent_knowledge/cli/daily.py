"""Restricted daily commands. The trusted launcher binds an absolute root and role."""
from argparse import Namespace
import json
from pathlib import Path
import re
import sys

from agent_knowledge.cli.main import dispatch
from agent_knowledge.records.batch import MAX_BYTES, unique
from agent_knowledge.records.model import request_id, valid_id
from agent_knowledge.records.service import Service
from agent_knowledge.search.agent import run
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.storage.store import Store
from agent_knowledge.usage.contract import require, sha


def _reader(root, argv):
    page = None
    match argv:
        case ["health"]:
            from agent_knowledge.search.health import reader_health
            return canonical(reader_health(root)) + b"\n"
        case []:
            return run(sys.stdin.buffer.read(2049), root=root)
        case ["read", entry, revision]:
            pass
        case [("selected-page" | "evidence") as kind, entry, revision, cursor]:
            # Offsets index at most 500,000 characters. Evidence starts at page 1.
            if not re.fullmatch(r"0|[1-9][0-9]{0,5}", cursor) or (kind == "evidence" and cursor == "0"):
                return b'{"state":"invalid_page"}\n'
            page = kind, int(cursor)
        case _:
            raise KBError("invalid_query")
    return run(b"", (valid_id(entry), sha(revision)), root=root, page=page)


def _submit(root, command, *, body_only=False, preview=False, owner_edit=False, reviewed=None):
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "size_limit")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        canonical(data)
    except (ValueError, RecursionError):
        raise KBError("invalid_json") from None
    require(type(data) is dict and data.get("operation", command) == command, "invalid_request")
    data["operation"] = command  # Part of the legacy request digest.
    if "id" in data:
        valid_id(data["id"])
    if "base_revision" in data:
        sha(data["base_revision"])
    parents = data.get("parent_revisions", [])
    require(type(parents) is list, "invalid_parents")
    for revision in parents:
        sha(revision)
    return Service(Store(root, read_only=preview)).submit_batch(
        [data], with_budget=command == "submit" or body_only or owner_edit,
        body_only=body_only, preview=preview, owner_edit=owner_edit, reviewed=reviewed)


def _owner(root, argv):
    args = Namespace(root=root, input=None, operation="submit", change_id=None, candidate_revision="1")
    match argv:
        case ["edit-prepare"]:
            from agent_knowledge.records.edit import prepare, read_request
            return prepare(Service(Store(root, read_only=True)), read_request(sys.stdin.buffer))
        case ["revise", "--edit"]:
            return _submit(root, "revise", owner_edit=True, preview=True)
        case ["revise", "--edit", "--reviewed", reviewed, "--apply"]:
            return _submit(root, "revise", owner_edit=True, reviewed=sha(reviewed))
        case ["verify-import"]:
            from agent_knowledge.records.receipt_verify import read_request, verify_import
            return verify_import(Service(Store(root, read_only=True)), read_request(sys.stdin.buffer))
        case ["verify-import", "--probe"]:
            from agent_knowledge.records.receipt_verify import read_request, probe_import
            return probe_import(Service(Store(root, read_only=True)), read_request(sys.stdin.buffer))
        case ["submit" | "revise"]:
            return _submit(root, argv[0])
        case ["revise", "--body-only"] | ["revise", "--body-only", "--apply"]:
            return _submit(root, "revise", body_only=True, preview=len(argv) == 2)
        case ["status" | "diagnose" | "index"]:
            pass
        case ["status", ("submit" | "revise") as operation, change, candidate]:
            args.operation = operation
            args.change_id = request_id(change)
            args.candidate_revision = request_id(candidate)
        case ["import-jsonl", "--change-id", change, *options]:
            args.change_id = request_id(change)
            args.apply = options[-1:] == ["--apply"]
            if args.apply:
                options.pop()
                if options[-2:-1] == ["--reviewed"]:
                    args.reviewed = sha(options.pop())
                    options.pop()
            if options:
                require(len(options) == 2 and options[0] == "--candidate-revision", "invalid_arguments")
                args.candidate_revision = request_id(options[1])
        case _:
            raise KBError("invalid_arguments")
    args.command = argv[0]
    return dispatch(args)


def main(root, role, argv) -> int:
    """Write one UTF-8 JSON response. A failed operation is never retried here."""
    code = 2
    try:
        require(role in ("reader", "owner") and type(argv) in (list, tuple)
                and all(type(arg) is str for arg in argv), "invalid_arguments")
        require(Path(root).is_absolute(), "invalid_root")
        if role == "reader":
            wire = _reader(root, argv)
            if json.loads(wire)["state"] in ("ready", "review", "no_candidate"):
                code = 0
        else:
            wire = canonical({"ok": True, "result": _owner(root, argv)}) + b"\n"
            code = 0
    except KBError as error:
        if role == "reader":
            wire = b'{"state":"invalid_query"}\n'
        else:
            # Some validation details contain user-supplied metadata.
            detail = error.detail if re.fullmatch(r"line [1-9][0-9]{0,3}", error.detail) else ""
            reason = error.code if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", error.code) else "unavailable"
            failure = {"ok": False, "error": reason, "detail": detail}
            if argv[:1] == ["status"] and reason in ("lock_access_denied", "lock_unavailable", "writer_busy"):
                failure.update(stage="lock", required_mode="read_only", next_action="reconcile_original_operation")
            wire = canonical(failure) + b"\n"
    except Exception as error:
        if role == "reader":
            wire = b'{"state":"unavailable"}\n'
        else:
            reason = "storage_unavailable" if isinstance(error, OSError) else "invalid_request_or_io_failure"
            wire = canonical({"ok": False, "error": reason}) + b"\n"
    try:
        sys.stdout.buffer.write(wire)
        sys.stdout.buffer.flush()
    except (OSError, ValueError):
        return 2
    return code
