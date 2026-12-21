"""Local owner CLI/stdio; request data cannot install identity or proof adapters."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from agent_knowledge.usage.adapter import UsageAdapter
from agent_knowledge.usage.contract import MAX_BYTES, require, shape
from agent_knowledge.usage.ledger import UsageLedger


def dispatch(adapter, request):
    require(type(request) is dict and type(request.get("op")) is str, "invalid_fields")
    op = request["op"]
    fields = {
        "task": {"task_id", "window_id", "data_kind", "retrieval_requested"},
        "search": {"request_id", "task_id", "query", "limit"},
        "read": {"request_id", "task_id", "knowledge_id", "revision", "mode", "navigation_id"},
        "report": {"kind", "event_id", "payload"},
        "resolve": {"event_id", "payload"},
        "outcome": {"event_id", "evidence_id"},
        "status": {"event_id"},
        "statistics": {"persist"},
    }
    require(op in fields, "unsupported_operation")
    shape(request, fields[op] | {"op"})
    data = {key: value for key, value in request.items() if key != "op"}
    if op == "task":
        return adapter.register_task(**data)
    if op == "search":
        return adapter.search(**data)
    if op == "read":
        return adapter.deliver(**data)
    if op == "report":
        return adapter.report(data["kind"], data["event_id"], data["payload"])
    if op == "resolve":
        return adapter.resolve(data["event_id"], data["payload"])
    if op == "outcome":
        return adapter.record_outcome(**data)
    if op == "status":
        result = adapter.ledger.get(data["event_id"])
        return {"state": "recorded" if result else "not_recorded", "event": result}
    require(type(data["persist"]) is bool, "invalid_boolean")
    return adapter.ledger.statistics(**data)


def execute(adapter, raw):
    try:
        require(len(raw) <= MAX_BYTES, "size_limit")
        result = dispatch(adapter, json.loads(raw))
        return {"ok": True, "result": result}
    except KBError as error:
        return {"ok": False, "error": error.code}
    except (ValueError, UnicodeError, RecursionError):
        return {"ok": False, "error": "invalid_json"}
    except OSError:
        return {"ok": False, "error": "local_io_unknown"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local usage ledger, no network or background capture")
    parser.add_argument("--knowledge-root", type=Path, required=True)
    parser.add_argument("--ledger-root", type=Path, required=True)
    parser.add_argument("command", choices=["init", "request", "serve-stdio", "statistics"])
    args = parser.parse_args(argv)
    try:
        service = Service(Store(args.knowledge_root))
        if args.command == "init":
            ledger = UsageLedger.create(args.ledger_root, service.store.identity["storage_id"])
            response = {"ok": True, "result": {"state": "initialized", "schema": "knowledge-usage-ledger/2"}}
        else:
            adapter = UsageAdapter(UsageLedger(args.ledger_root), service)
            if args.command == "statistics":
                response = {"ok": True, "result": adapter.ledger.statistics()}
            elif args.command == "request":
                response = execute(adapter, sys.stdin.buffer.read(MAX_BYTES + 1))
            else:
                for raw in iter(lambda: sys.stdin.buffer.readline(MAX_BYTES + 1), b""):
                    response = execute(adapter, raw)
                    sys.stdout.buffer.write(canonical(response) + b"\n")
                    sys.stdout.buffer.flush()
                    if len(raw) > MAX_BYTES:
                        return 1  # Do not interpret the tail of one oversized request as another.
                return 0
    except KBError as error:
        response = {"ok": False, "error": error.code}
    except OSError:
        response = {"ok": False, "error": "local_io_unknown"}
    sys.stdout.buffer.write(canonical(response) + b"\n")
    return 0 if response["ok"] else 1
