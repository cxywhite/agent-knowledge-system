"""Trusted local bridge between authorized reads and minimal usage observations."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import copy
from collections import OrderedDict

from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.records.service import Service
from agent_knowledge.usage.contract import identifier, payload, require, sha
from agent_knowledge.usage.ledger import UsageLedger


@dataclass(frozen=True)
class NavigationReceipt:
    navigation_id: str
    task_id: str
    knowledge_id: str
    knowledge_revision: str
    tree_version: str
    scope_revision: str
    control_checkpoint: str
    nodes: tuple[str, ...]


@dataclass(frozen=True)
class OutcomeReceipt:
    evidence_id: str
    task_id: str
    data_kind: str
    adoption_event_id: str | None
    knowledge_id: str | None
    knowledge_revision: str | None
    evidence_kind: str
    outcome: str
    independent_observation_id: str | None = None


class UsageAdapter:
    def __init__(self, ledger: UsageLedger, service: Service, *, actor_id=None,
                 navigation_adapter=None, evidence_adapter=None):
        require(ledger.manifest["knowledge_store_id"] == service.store.identity["storage_id"],
                "store_binding")
        if actor_id is None:
            require(service.context.caller == service.store.initial_policy["owner"], "actor_binding")
        self.actor_id = identifier(actor_id or ledger.policy["owner_actor_id"])
        self.ledger, self.service = ledger, service
        require(navigation_adapter is None or callable(navigation_adapter), "invalid_adapter")
        require(evidence_adapter is None or callable(evidence_adapter), "invalid_adapter")
        self.navigation_adapter = navigation_adapter
        self.evidence_adapter = evidence_adapter
        self.cache = OrderedDict()
        self.cache_bytes = 0

    def register_task(self, task_id, window_id, *, data_kind="real_observation", retrieval_requested=True):
        return self.ledger.append("task", task_id, self.actor_id, {
            "task_id": task_id, "window_id": window_id, "data_kind": data_kind,
            "retrieval_requested": retrieval_requested})

    def _task(self, task_id):
        row = self.ledger.get(identifier(task_id))
        require(row is not None and row["kind"] == "task", "task_missing")
        require(row["actor_id"] == self.actor_id, "actor_binding")
        return row["payload"]

    def _existing(self, event_id, kind):
        row = self.ledger.get(identifier(event_id))
        if row is not None:
            require(row["kind"] == kind and row["actor_id"] == self.actor_id, "id_conflict")
        return row

    def search(self, request_id, task_id, query, *, limit=5):
        require(not getattr(self.navigation_adapter, "requires_task_delivery", False),
                "task_delivery_required")
        task = self._task(task_id)
        require(task["retrieval_requested"], "retrieval_not_requested")
        require(type(query) is str and 0 < len(query) <= 2000 and type(limit) is int and 1 <= limit <= 50,
                "invalid_query")
        fingerprint = digest(canonical({"task_id": task_id, "query": query, "limit": limit}))
        old = self._existing(request_id, "search")
        if old:
            require(old["payload"]["request_fingerprint"] == fingerprint, "id_conflict")
            # Results were not retained. Reconciliation returns the frozen receipt only.
            return {"receipt": old, "result": None, "replayed": True}
        result = self.service.search(query, limit=limit)
        record = {key: result[key] for key in ("match_status", "coverage_status", "generation",
                  "index_generation", "control_checkpoint", "scope_revision")}
        record.update(task_id=task_id, request_fingerprint=fingerprint)
        receipt = self.ledger.append("search", request_id, self.actor_id, record)
        return {"receipt": receipt, "result": result, "replayed": False}

    def _entry(self, knowledge_id, revision):
        identifier(knowledge_id)
        sha(revision)
        result = self.service.read(knowledge_id, revision)
        matches = [item for item in result["entries"] if item["id"] == knowledge_id and item["revision"] == revision]
        require(len(matches) == 1, "exact_revision_required")
        return matches[0]

    def _cache(self, entry):
        key = (entry["id"], entry["revision"])
        if key in self.cache:
            _, size = self.cache.pop(key)
            self.cache_bytes -= size
        size = len(canonical(entry))
        if size <= 4 * 1024 * 1024:
            while self.cache and self.cache_bytes + size > 4 * 1024 * 1024:
                _, (_, old_size) = self.cache.popitem(last=False)
                self.cache_bytes -= old_size
            self.cache[key] = (copy.deepcopy(entry), size)
            self.cache_bytes += size

    def deliver(self, request_id, task_id, knowledge_id, revision, *, mode="direct", navigation_id=None):
        require(not getattr(self.navigation_adapter, "requires_task_delivery", False),
                "task_delivery_required")
        require(self._task(task_id)["retrieval_requested"], "retrieval_not_requested")
        require(type(mode) is str and mode in {"direct", "cache", "navigation", "unknown"}, "invalid_mode")
        require((mode == "navigation") == (navigation_id is not None), "invalid_navigation")
        old = self._existing(request_id, "delivery")
        if old:
            previous = old["payload"]
            require((previous["task_id"], previous["knowledge_id"], previous["knowledge_revision"],
                     previous["mode"], previous["navigation_id"]) ==
                    (task_id, knowledge_id, revision, mode, navigation_id), "id_conflict")
        # Even replay/cache must pass today's authorization, including revoked scope.
        current = self._entry(knowledge_id, revision)
        if old:
            self._cache(current)
            return {"receipt": old, "entry": current, "replayed": True}
        nav = None
        if mode == "cache":
            key = (knowledge_id, revision)
            require(key in self.cache, "cache_miss")
            cached = self.cache[key][0]
            require(cached["body"] == current["body"], "integrity_error")
            current["body"] = cached["body"]
        if mode == "navigation":
            identifier(navigation_id)
            require(self.navigation_adapter is not None, "navigation_adapter_required")
            try:
                proof = self.navigation_adapter(navigation_id)
            except Exception:
                raise KBError("navigation_unavailable") from None
            require(type(proof) is NavigationReceipt, "untrusted_navigation")
            require((proof.navigation_id, proof.task_id, proof.knowledge_id, proof.knowledge_revision,
                     proof.scope_revision, proof.control_checkpoint) ==
                    (navigation_id, task_id, knowledge_id, revision, current["scope_revision"],
                     current["control_checkpoint"]), "navigation_binding")
            require(type(proof.nodes) is tuple, "untrusted_navigation")
            nav = {"tree_version": proof.tree_version, "scope_revision": proof.scope_revision,
                   "nodes": list(proof.nodes)}
        record = {"task_id": task_id, "knowledge_id": knowledge_id, "knowledge_revision": revision,
                  "mode": mode, "navigation_id": navigation_id, "navigation": nav,
                  "classification": {"ref": digest(canonical({"topic_id": current["meta"]["topic_id"]})),
                                     "version": current["generation"]},
                  "scope_revision": current["scope_revision"], "control_checkpoint": current["control_checkpoint"]}
        receipt = self.ledger.append("delivery", request_id, self.actor_id, record)
        self._cache(current)
        return {"receipt": receipt, "entry": current, "replayed": False}

    def report(self, kind, event_id, value):
        require(type(kind) is str and kind in {"adoption", "assessment", "retraction", "correction"}, "unsupported_report")
        return self.ledger.append(kind, event_id, self.actor_id, payload(kind, value))

    def resolve(self, event_id, value):
        require(self.actor_id in self.ledger.policy["maintenance_actor_ids"], "maintenance_required")
        return self.ledger.append("resolution", event_id, self.actor_id, payload("resolution", value))

    def record_outcome(self, event_id, evidence_id):
        identifier(evidence_id)
        old = self._existing(event_id, "outcome")
        if old:
            require(old["payload"]["evidence_id"] == evidence_id, "id_conflict")
            return old
        require(self.evidence_adapter is not None, "evidence_adapter_required")
        try:
            proof = self.evidence_adapter(evidence_id)
        except Exception:
            raise KBError("evidence_unavailable") from None
        require(type(proof) is OutcomeReceipt, "untrusted_evidence")
        value = asdict(proof)
        task = self._task(value["task_id"])
        require(value.pop("data_kind") == task["data_kind"] and value["evidence_id"] == evidence_id,
                "evidence_binding")
        value = payload("outcome", value)
        for record in self.ledger.records():
            if record["kind"] == "outcome" and record["payload"]["evidence_id"] == evidence_id:
                require(canonical(record["payload"]) == canonical(value), "evidence_conflict")
        return self.ledger.append("outcome", event_id, self.actor_id, value)
