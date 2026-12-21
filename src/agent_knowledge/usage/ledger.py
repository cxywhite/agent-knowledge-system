"""Exclusive local usage side ledger. v1 observation stores are never migrated."""
from __future__ import annotations

import json
from pathlib import Path
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, check_local, digest, new_root, read_bytes, write_new
from agent_knowledge.usage.contract import MAX_BYTES, event, identifier, require, shape, validate_event


def _json(root, relative, limit=MAX_BYTES):
    data = read_bytes(root, relative, limit)
    try:
        value = json.loads(data)
        require(canonical(value) == data, "integrity_error")
        return value
    except (ValueError, RecursionError):
        raise KBError("invalid_json") from None


class UsageLedger:
    """Local trusted adapter API; not an authenticated multi-user service."""

    @classmethod
    def create(cls, root, knowledge_store_id, *, owner_actor_id=None, node_id=None,
               maintenance_actor_ids=None, max_events=10000, max_bytes=32 * 1024 * 1024,
               max_views=256, max_view_bytes=32 * 1024 * 1024):
        owner = identifier(owner_actor_id or str(uuid.uuid4()))
        node = identifier(node_id or str(uuid.uuid4()))
        maintenance = sorted(set(maintenance_actor_ids if maintenance_actor_ids is not None else [owner]))
        for actor in maintenance:
            identifier(actor)
        identifier(knowledge_store_id)
        require(type(max_events) is int and 1 <= max_events <= 20000, "invalid_budget")
        require(type(max_bytes) is int and MAX_BYTES <= max_bytes <= 256 * 1024 * 1024, "invalid_budget")
        require(type(max_views) is int and 1 <= max_views <= 1000, "invalid_budget")
        require(type(max_view_bytes) is int and MAX_BYTES <= max_view_bytes <= 256 * 1024 * 1024,
                "invalid_budget")
        policy = {"node_id": node, "owner_actor_id": owner, "maintenance_actor_ids": maintenance}
        policy["control_checkpoint"] = digest(canonical(policy))
        manifest = {"schema": "knowledge-usage-ledger/2", "mode": "local_single_owner",
                    "knowledge_store_id": knowledge_store_id, "policy": policy,
                    "max_events": max_events, "max_bytes": max_bytes,
                    "max_views": max_views, "max_view_bytes": max_view_bytes}
        root = new_root(Path(root))
        write_new(root, "store.json", canonical(manifest))
        return cls(root)

    def __init__(self, root):
        self.root = check_local(Path(root))
        manifest = _json(self.root, "store.json")
        shape(manifest, {"schema", "mode", "knowledge_store_id", "policy", "max_events", "max_bytes",
                         "max_views", "max_view_bytes"})
        require(manifest["schema"] == "knowledge-usage-ledger/2" and
                manifest["mode"] == "local_single_owner", "schema_version")
        identifier(manifest["knowledge_store_id"])
        policy = manifest["policy"]
        shape(policy, {"node_id", "owner_actor_id", "maintenance_actor_ids", "control_checkpoint"})
        identifier(policy["node_id"])
        identifier(policy["owner_actor_id"])
        require(type(policy["maintenance_actor_ids"]) is list, "invalid_policy")
        for actor in policy["maintenance_actor_ids"]:
            identifier(actor)
        require(policy["maintenance_actor_ids"] == sorted(set(policy["maintenance_actor_ids"])), "invalid_policy")
        require(policy["control_checkpoint"] == digest(canonical({k: v for k, v in policy.items()
                if k != "control_checkpoint"})), "invalid_policy")
        require(type(manifest["max_events"]) is int and 1 <= manifest["max_events"] <= 20000, "invalid_budget")
        require(type(manifest["max_bytes"]) is int and MAX_BYTES <= manifest["max_bytes"] <= 256 * 1024 * 1024,
                "invalid_budget")
        require(type(manifest["max_views"]) is int and 1 <= manifest["max_views"] <= 1000, "invalid_budget")
        require(type(manifest["max_view_bytes"]) is int and MAX_BYTES <= manifest["max_view_bytes"] <= 256 * 1024 * 1024,
                "invalid_budget")
        self.manifest = manifest
        self.policy = policy

    def get(self, event_id):
        identifier(event_id)
        relative = "events/" + event_id + ".json"
        path = check_local(self.root / relative, must_exist=False)
        if not path.exists():
            return None
        row = validate_event(_json(self.root, relative))
        require(row["event_id"] == event_id and row["node_id"] == self.policy["node_id"], "identity_mismatch")
        return row

    def records(self):
        for path in self.root.iterdir():
            check_local(path)
            require(path.name in {"store.json", "events", "views"}, "unexpected_store_entry")
        directory = check_local(self.root / "events", must_exist=False)
        if not directory.exists():
            return []
        require(directory.is_dir(), "unsafe_path")
        records = []
        total = 0
        for path in sorted(directory.iterdir()):
            check_local(path)
            require(path.is_file() and path.suffix == ".json", "unexpected_store_entry")
            identifier(path.stem)
            total += path.stat().st_size
            require(len(records) < self.manifest["max_events"] and total <= self.manifest["max_bytes"], "budget_exceeded")
            records.append(self.get(path.stem))
        return records

    def append(self, kind, event_id, actor_id, value):
        """Privileged adapter boundary; never expose this method as raw RPC."""
        row = event(kind, event_id, self.policy["node_id"], actor_id, value)
        data = canonical(row)
        require(len(data) <= MAX_BYTES, "size_limit")
        old = self.get(event_id)
        if old is not None:
            require(canonical(old) == data, "id_conflict")
            return old
        records = self.records()  # Refuse new writes if any earlier artifact is incomplete.
        require(len(records) < self.manifest["max_events"] and
                sum(len(canonical(item)) for item in records) + len(data) <= self.manifest["max_bytes"],
                "budget_exceeded")
        try:
            write_new(self.root, "events/" + event_id + ".json", data)
        except KBError as exc:
            if exc.code != "target_exists":
                raise
            old = self.get(event_id)
            require(old is not None and canonical(old) == data, "id_conflict")
            return old
        return self.get(event_id)

    def statistics(self, *, persist=False):
        from agent_knowledge.usage.projection import project
        view = project(self.records(), self.policy)
        if persist:
            data = canonical(view)
            relative = "views/" + digest(data) + ".json"
            path = check_local(self.root / relative, must_exist=False)
            if path.exists():
                require(read_bytes(self.root, relative) == data, "integrity_error")
            else:
                folder = check_local(self.root / "views", must_exist=False)
                files = list(folder.iterdir()) if folder.exists() else []
                sizes = []
                for old in files:
                    check_local(old)
                    require(old.is_file(), "unexpected_store_entry")
                    sizes.append(old.stat().st_size)
                require(len(files) < self.manifest["max_views"] and
                        sum(sizes) + len(data) <= self.manifest["max_view_bytes"], "view_budget_exceeded")
                write_new(self.root, relative, data)
        return view
