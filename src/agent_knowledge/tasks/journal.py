"""Bounded, immutable stage 3B operations in a separate local Store.

Acquire the knowledge Store before this journal. get/append require this
journal's lock on the calling thread. A lock exposes one verified snapshot;
append revalidates before writing and reads back its committed operation.
Uncommitted objects, manifests and torn markers are retained and fail closed.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import json
import math
import os
from pathlib import Path
import re
import threading

from agent_knowledge.storage.safeio import KBError, canonical, check_local, digest, read_bytes
from agent_knowledge.storage.store import Store
from agent_knowledge.usage.contract import identifier, require, sha

SCHEMA = "task-operation-journal/1"
KINDS = frozenset({"workset", "navigation", "delivery"})
MAX_RECORDS = 4096
MAX_PAYLOAD_BYTES = 256 * 1024
MAX_BYTES = 256 * 1024 * 1024
_HELD = threading.local()
_BASE = {"identity.json", "policy.json", "ready.json", "writer.lock"}
_PATTERNS = {
    "objects": r"[0-9a-f]{64}-[0-9a-f]{24}\.bin",
    "manifests": r"[0-9]{12}-[0-9a-f]{32}\.json",
    "commits": r"[0-9]{12}-[0-9a-f]{32}\.json",
}


def journal_lock_held():
    """Used before acquiring a knowledge lock, including via another handle."""
    return bool(getattr(_HELD, "roots", ()))


def _payload(value, limit):
    require(type(value) is dict, "invalid_operation_payload")
    pending, count, strings = [(value, 0)], 0, 0
    while pending:
        item, depth = pending.pop()
        count += 1
        require(depth <= 32 and count <= 20000, "size_limit")
        if type(item) is dict:
            require(len(item) <= 20000, "size_limit")
            for key, child in item.items():
                require(type(key) is str, "invalid_operation_payload")
                pending.extend(((key, depth + 1), (child, depth + 1)))
        elif type(item) is list:
            require(len(item) <= 20000, "size_limit")
            pending.extend((child, depth + 1) for child in item)
        elif type(item) is str:
            try:
                strings += len(item.encode("utf-8"))
            except UnicodeError:
                raise KBError("invalid_operation_payload") from None
            require(strings <= limit, "size_limit")
        elif type(item) is int:
            require(item.bit_length() <= 64, "invalid_operation_payload")
        elif type(item) is float:
            require(math.isfinite(item), "invalid_operation_payload")
        else:
            require(item is None or type(item) is bool, "invalid_operation_payload")
    raw = canonical(value)
    require(len(raw) <= limit, "size_limit")
    return json.loads(raw)


class OperationJournal:
    @classmethod
    def create(cls, root, knowledge_store_id, *, max_records=MAX_RECORDS,
               max_payload_bytes=MAX_PAYLOAD_BYTES):
        identifier(knowledge_store_id)
        require(type(max_records) is int and 1 <= max_records <= MAX_RECORDS, "invalid_budget")
        require(type(max_payload_bytes) is int and
                1 <= max_payload_bytes <= MAX_PAYLOAD_BYTES, "invalid_budget")
        store = Store.create(Path(root), owner="journal", project="operations")
        with store.locked():
            store.append({"type": "task_journal_init", "schema": SCHEMA,
                          "knowledge_store_id": knowledge_store_id,
                          "journal_store_id": store.identity["storage_id"],
                          "max_records": max_records, "max_payload_bytes": max_payload_bytes})
        return cls(root, knowledge_store_id)

    def __init__(self, root, knowledge_store_id):
        self._knowledge_store_id = identifier(knowledge_store_id)
        self.store = Store(Path(root))
        self.root = self.store.root
        require(self.store.identity["storage_id"] != knowledge_store_id, "store_binding")
        self._owner = None
        self._records = None
        self._manifest = None
        # Windows denies reads of writer.lock's byte while Store holds it.
        self._base_digests = {name: digest(read_bytes(self.root, name, 65536))
                              for name in _BASE - {"writer.lock"}}
        with self.locked():
            pass

    @property
    def knowledge_store_id(self):
        return self._knowledge_store_id

    @property
    def manifest(self):
        return copy.deepcopy(self._manifest)

    @contextmanager
    def locked(self):
        key = os.path.normcase(str(self.root))
        roots = getattr(_HELD, "roots", set())
        require(key not in roots, "writer_reentry")
        with self.store.locked():
            _HELD.roots = roots | {key}
            self._owner = threading.get_ident()
            try:
                self._read()
                yield self
            finally:
                self._owner = None
                self._records = None
                _HELD.roots = roots

    def _require_lock(self):
        require(self._owner == threading.get_ident() and self.store._held, "writer_lock_required")

    def _files(self):
        found, total = set(), 0
        for path in self.root.iterdir():
            check_local(path)
            if path.name in _BASE:
                require(path.is_file(), "journal_integrity")
                if path.name == "writer.lock":
                    require(path.stat().st_size == 1, "journal_integrity")
                found.add(path.name)
                total += path.stat().st_size
                continue
            require(path.name in _PATTERNS and path.is_dir(), "journal_incomplete")
            for child in path.iterdir():
                check_local(child)
                require(child.is_file() and re.fullmatch(_PATTERNS[path.name], child.name),
                        "journal_incomplete")
                found.add(path.name + "/" + child.name)
                total += child.stat().st_size
                require(len(found) <= 4 + 3 * (MAX_RECORDS + 1) and total <= MAX_BYTES,
                        "budget_exceeded")
        require(_BASE <= found, "journal_integrity")
        return found

    def _json(self, path, limit):
        raw = read_bytes(self.root, path, limit)
        try:
            value = json.loads(raw)
            require(canonical(value) == raw, "journal_integrity")
            return value
        except (ValueError, UnicodeError, RecursionError):
            raise KBError("journal_integrity") from None

    def _read(self):
        self._require_lock()
        files = self._files()
        require(all(digest(read_bytes(self.root, name, 65536)) == expected
                    for name, expected in self._base_digests.items()), "journal_integrity")
        snapshot = self.store.snapshot()
        require(not snapshot["incomplete"], "journal_incomplete")
        require(1 <= snapshot["sequence"] <= MAX_RECORDS + 1, "journal_integrity")
        # Store attaches _objects to decoded events. It is transaction metadata,
        # never a caller field or part of an operation's fingerprint/payload.
        events = []
        for row in snapshot["events"]:
            event = row["event"]
            require(event.get("_objects") == {}, "journal_integrity")
            events.append({key: value for key, value in event.items() if key != "_objects"})
        expected_files = set(_BASE)
        commits = sorted(name for name in files if name.startswith("commits/"))
        require(len(commits) == len(events), "journal_incomplete")
        for index, path in enumerate(commits):
            marker = self._json(path, 16384)
            require(type(marker) is dict and set(marker) == {"payload", "length", "digest"},
                    "journal_integrity")
            payload = marker["payload"]
            require(type(payload) is dict and payload.get("sequence") == index + 1, "journal_integrity")
            manifest_ref = payload["manifest"]
            manifest = self._json(manifest_ref["path"], 16384)
            require(type(manifest) is dict and set(manifest) ==
                    {"format", "sequence", "previous", "event", "objects"}
                    and manifest["format"] == 1 and manifest["objects"] == {}, "journal_integrity")
            require(canonical(events[index]) == self.store.get_object(manifest["event"]),
                    "journal_integrity")
            expected_files.update((path, manifest_ref["path"], manifest["event"]["path"]))
        require(files == expected_files, "journal_incomplete")
        init = events[0]
        require(set(init) == {"type", "schema", "knowledge_store_id", "journal_store_id",
                              "max_records", "max_payload_bytes"}
                and init["type"] == "task_journal_init" and init["schema"] == SCHEMA, "journal_integrity")
        require(init["knowledge_store_id"] == self.knowledge_store_id and
                init["journal_store_id"] == self.store.identity["storage_id"], "store_binding")
        require(type(init["max_records"]) is int and 1 <= init["max_records"] <= MAX_RECORDS
                and type(init["max_payload_bytes"]) is int
                and 1 <= init["max_payload_bytes"] <= MAX_PAYLOAD_BYTES, "journal_integrity")
        require(len(events) - 1 <= init["max_records"], "budget_exceeded")
        records = {}
        for event in events[1:]:
            require(set(event) == {"type", "schema", "knowledge_store_id", "record"}
                    and event["type"] == "task_journal_operation" and event["schema"] == SCHEMA
                    and event["knowledge_store_id"] == self.knowledge_store_id, "journal_integrity")
            record = event["record"]
            require(type(record) is dict and set(record) ==
                    {"kind", "operation_id", "fingerprint", "payload"}, "journal_integrity")
            require(type(record["kind"]) is str and record["kind"] in KINDS, "journal_integrity")
            op = identifier(record["operation_id"])
            sha(record["fingerprint"])
            _payload(record["payload"], init["max_payload_bytes"])
            require(op not in records, "journal_integrity")
            records[op] = record
        self._manifest, self._records = init, records

    def get(self, operation_id):
        self._require_lock()
        identifier(operation_id)
        require(self._records is not None, "journal_incomplete")
        return copy.deepcopy(self._records.get(operation_id))

    def append(self, kind, operation_id, fingerprint, payload):
        self._require_lock()
        require(type(kind) is str and kind in KINDS, "invalid_kind")
        identifier(operation_id)
        sha(fingerprint)
        self._read()
        record = {"kind": kind, "operation_id": operation_id, "fingerprint": fingerprint,
                  "payload": _payload(payload, self._manifest["max_payload_bytes"])}
        old = self._records.get(operation_id)
        if old is not None:
            require(canonical(old) == canonical(record), "id_conflict")
            return copy.deepcopy(old)
        require(len(self._records) < self._manifest["max_records"], "budget_exceeded")
        # Invalidate this lock's cache before a potentially partial write.
        self._records = None
        self.store.append({"type": "task_journal_operation", "schema": SCHEMA,
                           "knowledge_store_id": self.knowledge_store_id, "record": record})
        self._read()
        require(self._records.get(operation_id) == record, "journal_integrity")
        return copy.deepcopy(self._records[operation_id])
