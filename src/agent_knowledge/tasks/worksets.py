"""Small local task reference sets; no network, execution or publication."""
from __future__ import annotations
import copy
import uuid
from contextlib import contextmanager
from dataclasses import asdict

from agent_knowledge.search.assess import assess
from agent_knowledge.catalog.contract import deduplicate_refs, reference, ref_key, MAX_DEPENDENCIES
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.search.index import query_segments
from agent_knowledge.tasks.context import TrustedMaterial
from agent_knowledge.tasks.journal import journal_lock_held
from agent_knowledge.usage.contract import event, identifier, require

SCHEMA = "local-task-workset/1"
STRATEGY = "exact-closure-fulltext-v1"


class Worksets:
    def __init__(self, catalog, journal, trusted_tasks, usage_adapter=None, material_provider=None):
        require(trusted_tasks.catalog is catalog, "store_binding")
        require(journal.knowledge_store_id == catalog.store.identity["storage_id"], "store_binding")
        require(material_provider is None or callable(material_provider), "invalid_adapter")
        if usage_adapter is not None:
            require(usage_adapter.service.store is catalog.store and
                    usage_adapter.service.context == catalog.service.context, "store_binding")
        self.catalog, self.service, self.store = catalog, catalog.service, catalog.store
        self.journal, self.trust = journal, trusted_tasks
        self.usage, self.material_provider = usage_adapter, material_provider

    @contextmanager
    def _locked(self):
        require(not journal_lock_held(), "lock_order")
        with self.store.locked(), self.journal.locked():
            yield

    def _state(self):
        try:
            return self.catalog._state()
        except KBError as error:
            if error.code in {"missing_object", "integrity_error", "invalid_json"}:
                raise KBError("current_state_unavailable") from None
            raise

    def _assessment(self, state, cat, context, ref, entry):
        entry = copy.deepcopy(entry)
        missing_original = not entry["meta"].get("preconditions")
        binding = self.catalog._binding(cat, ref)
        if binding:
            app = binding["definition"]["applicability"]
            for key, field in (("project_ids", "project_id"), ("task_types", "task_type")):
                if app[key] is not None:
                    entry["meta"].setdefault("preconditions", []).append(
                        {"field": field, "op": "in", "value": app[key]})
        environment = dict(context.environment, project_id=context.project_id, task_type=context.task_type)
        result = assess(entry, environment, context.purpose, self.service._overlay(state, entry))
        if result["state"] != "inapplicable" and (missing_original or
                entry["meta"].get("required_extensions")):
            return "unknown"
        return result["state"]

    def _closure(self, state, cat, context, root):
        pending, found = [reference(root)], {}
        while pending:
            ref = pending.pop()
            key = ref_key(ref)
            if key in found:
                continue
            require(len(found) < MAX_DEPENDENCIES, "unavailable")
            entry = self.trust.entry(state, cat, context, ref)
            found[key] = {"ref": ref, "entry": entry,
                          "assessment": self._assessment(state, cat, context, ref, entry)}
            binding = self.catalog._binding(cat, ref)
            if binding:
                pending.extend(binding["definition"]["required_refs"])
        return found

    def _load(self, operation_id, state, cat, *, allow_stale=False):
        identifier(operation_id)
        row = self.journal.get(operation_id)
        require(row is not None and row["kind"] == "workset", "unavailable")
        manifest = row["payload"]
        context = self.trust.current(manifest["task_id"], state, cat)
        require(manifest["snapshot"]["context_digest"] == self.trust.fingerprint(context), "unavailable")
        if not allow_stale and manifest["snapshot"] != self.trust.stamp(state, cat, context):
            return {"state": "needs_refresh"}, context
        for item in manifest["selected"]:
            self._closure(state, cat, context, item["ref"])
        return copy.deepcopy(manifest), context

    def build(self, operation_id, task_id, *, seeds=None, query=None, view_id=None,
              budget_entries=16, budget_bytes=65536, previous_operation_id=None):
        identifier(operation_id); identifier(task_id)
        seeds = deduplicate_refs([] if seeds is None else seeds)
        require(query is None or (type(query) is str and 0 < len(query.strip()) <= 2000), "invalid_query")
        require(type(budget_entries) is int and 1 <= budget_entries <= MAX_DEPENDENCIES and
                type(budget_bytes) is int and 256 <= budget_bytes <= 1024 * 1024, "invalid_budget")
        if view_id is not None:
            identifier(view_id)
        if previous_operation_id is not None:
            identifier(previous_operation_id)
        fingerprint = digest(canonical({"task_id": task_id, "seeds": seeds, "query": query,
            "view_id": view_id, "budget_entries": budget_entries, "budget_bytes": budget_bytes,
            "previous_operation_id": previous_operation_id}))
        with self._locked():
            state, cat = self._state()
            context = self.trust.current(task_id, state, cat)
            old = self.journal.get(operation_id)
            if old:
                require(old["kind"] == "workset" and old["fingerprint"] == fingerprint, "id_conflict")
                return self._load(operation_id, state, cat)[0]
            previous = None
            if previous_operation_id:
                old = self.journal.get(previous_operation_id)
                require(old is not None and old["kind"] == "workset" and
                        old["payload"]["task_id"] == task_id, "unavailable")
                previous = old["payload"]["revision"]
            roots = []
            discovery_limited = False
            discovery = {"method": "explicit_references", "match_status": "no_match",
                         "coverage_status": "not_searched"}
            if query is not None:
                allowed = set()
                for eid, heads in state["heads"].items():
                    if eid in state["routes"]:
                        continue
                    for revision in heads:
                        ref = {"knowledge_space": cat["space"], "id": eid, "revision": revision}
                        try:
                            self.trust.entry(state, cat, context, ref)
                            allowed.add((eid, revision))
                        except KBError as error:
                            if error.code != "unavailable":
                                raise
                segments = [self.service._segment(seg["ref"]) for seg in state["segments"]]
                hits = query_segments(segments, query, allowed, limit=MAX_DEPENDENCIES + 1)
                discovery_limited = len(hits) > MAX_DEPENDENCIES
                roots.extend(({"knowledge_space": cat["space"], "id": h["id"],
                               "revision": h["revision"]}, "full_text") for h in hits[:MAX_DEPENDENCIES])
                discovery = {"method": "full_authorized_index",
                    "match_status": "found" if any(h["match_status"] == "found" for h in hits)
                    else "weak_match" if hits else "no_match",
                    "coverage_status": "complete" if state["index_content_generation"] ==
                    state["content_generation"] else "incomplete"}
            roots.extend((ref, "explicit") for ref in seeds)
            view_snapshot = None
            if view_id is not None:
                view = self.catalog._lookup(state, cat, "view", view_id)
                require(self.trust.object_allowed(state, cat, context, view), "unavailable")
                view_snapshot = {"id": view_id, "revision": view["revision"]}
                for item in self.catalog._members(state, cat, view["definition"]["selector"]):
                    try:
                        self.trust.entry(state, cat, context, item["ref"])
                    except KBError as error:
                        if error.code != "unavailable":
                            raise
                        continue
                    roots.append((item["ref"], "view"))
            selected, selected_data, seen_roots = {}, {}, set()
            unavailable = unresolved = False
            over_budget = discovery_limited
            used_bytes = len(canonical(self._payload(context, [], [])))
            for ref, reason in roots:
                root_key = ref_key(ref)
                if root_key in seen_roots:
                    continue
                seen_roots.add(root_key)
                try:
                    bundle = self._closure(state, cat, context, ref)
                except KBError as error:
                    if error.code != "unavailable":
                        raise
                    unavailable = True
                    continue
                additions = {key: row for key, row in bundle.items() if key not in selected}
                candidate_data = dict(selected_data)
                for key, row in additions.items():
                    candidate_data[key] = {"ref": row["ref"], "title": row["entry"]["meta"]["title"],
                                           "body": row["entry"]["body"], "assessment": row["assessment"]}
                size = len(canonical(self._payload(context, [candidate_data[k] for k in sorted(candidate_data)], [])))
                if len(selected) + len(additions) > budget_entries or size > budget_bytes:
                    over_budget = True
                    continue
                for key, row in additions.items():
                    selected[key] = {"ref": row["ref"], "assessment": row["assessment"],
                                     "reason": reason if key == root_key else "required_dependency"}
                    unresolved |= row["assessment"] != "applicable"
                selected_data = candidate_data
                used_bytes = size
            dependency = ("unavailable" if unavailable else "budget_blocked" if over_budget and not selected else
                          "conditions_unresolved" if unresolved else "complete")
            status = ("needs_review" if dependency != "complete" or discovery["coverage_status"] == "incomplete"
                      else "ready" if selected else "no_match")
            manifest = {"schema": SCHEMA, "workset_id": str(uuid.uuid5(uuid.UUID(cat["space"]), task_id)),
                "operation_id": operation_id, "parent_revision": previous, "task_id": task_id,
                "project_id": context.project_id, "task_type": context.task_type,
                "snapshot": self.trust.stamp(state, cat, context), "view_snapshot": view_snapshot,
                "selected": [selected[k] for k in sorted(selected)], "status": status,
                "dependency_status": dependency, "selection_omitted": over_budget,
                "discovery": discovery, "strategy_version": STRATEGY,
                "budget": {"max_entries": budget_entries, "max_bytes": budget_bytes,
                           "used_entries": len(selected), "used_bytes": used_bytes},
                "actionable": False, "offline_complete": False}
            manifest["revision"] = digest(canonical(manifest))
            self.journal.append("workset", operation_id, fingerprint, manifest)
            return copy.deepcopy(manifest)

    def get(self, operation_id):
        with self._locked():
            state, cat = self._state()
            return self._load(operation_id, state, cat)[0]

    @staticmethod
    def _payload(context, knowledge, materials):
        return {"schema": "local-reference-payload/1", "role": "reference_data",
                "recipient_id": context.recipient_id, "purpose": context.purpose,
                "knowledge": knowledge, "materials": materials,
                "actionable": False, "offline_complete": False}

    def _prepare(self, operation_id, recipient_id, purpose, material_ids, state, cat, *, allow_stale=False):
        manifest, context = self._load(operation_id, state, cat, allow_stale=allow_stale)
        require(manifest.get("state") != "needs_refresh", "needs_refresh")
        require((recipient_id, purpose) == (context.recipient_id, context.purpose), "recipient_binding")
        require(manifest["dependency_status"] not in {"unavailable", "budget_blocked"}, "unavailable")
        knowledge = {}
        for item in manifest["selected"]:
            for key, row in self._closure(state, cat, context, item["ref"]).items():
                knowledge[key] = {"ref": row["ref"], "title": row["entry"]["meta"]["title"],
                                  "body": row["entry"]["body"], "assessment": row["assessment"]}
        materials = []
        for material_id in material_ids:
            try:
                require(self.material_provider is not None, "material_unavailable")
                material = self.material_provider(material_id)
                require(type(material) is TrustedMaterial and material.material_id == material_id and
                        material.kind in {"history", "summary", "tool_result"} and
                        material.context_digest == self.trust.fingerprint(context), "material_unavailable")
                require(type(material.text) is str and len(material.text.encode()) <= 65536 and
                        type(material.sources) is tuple and 1 <= len(material.sources) <= 64, "material_unavailable")
                sources = deduplicate_refs(list(material.sources))
                for ref in sources:
                    for key, row in self._closure(state, cat, context, ref).items():
                        require(row["assessment"] == "applicable", "material_unavailable")
                        knowledge[key] = {"ref": row["ref"], "title": row["entry"]["meta"]["title"],
                                          "body": row["entry"]["body"], "assessment": row["assessment"]}
                materials.append({"kind": material.kind, "text": material.text, "sources": sources})
            except Exception:
                raise KBError("material_unavailable") from None
        payload = self._payload(context, [knowledge[k] for k in sorted(knowledge)], materials)
        # Budget applies to the complete final payload, including historical material.
        require(len(knowledge) <= manifest["budget"]["max_entries"] and
                len(canonical(payload)) <= manifest["budget"]["max_bytes"], "payload_budget")
        # A provider must not change task authority while producing materials.
        require(self.trust.fingerprint(self.trust.current(context.task_id, state, cat)) ==
                self.trust.fingerprint(context), "context_unavailable")
        return payload, context

    @staticmethod
    def _material_ids(material_ids):
        values = [] if material_ids is None else material_ids
        require(type(values) is list and len(values) <= 32, "invalid_materials")
        for value in values:
            identifier(value)
        require(len(values) == len(set(values)), "invalid_materials")
        return values

    def prepare(self, operation_id, *, recipient_id, purpose, material_ids=None):
        material_ids = self._material_ids(material_ids)
        with self._locked():
            state, cat = self._state()
            return self._prepare(operation_id, recipient_id, purpose, material_ids, state, cat)[0]

    def _task_event(self, context):
        row = self.usage.ledger.get(context.task_id)
        if row is not None:
            require(row["kind"] == "task" and row["actor_id"] == self.usage.actor_id, "id_conflict")
            require(row["payload"]["data_kind"] == context.data_kind, "task_binding")
            require(row["payload"]["retrieval_requested"], "retrieval_not_requested")
            return row
        return event("task", context.task_id, self.usage.ledger.policy["node_id"],
            self.usage.actor_id, {"task_id": context.task_id,
                "window_id": str(uuid.uuid5(uuid.UUID(context.task_id), "usage-window")),
                "data_kind": context.data_kind, "retrieval_requested": True})

    def _navigation(self, navigation_id, state, cat, context, payload, *, allow_stale):
        if navigation_id is None:
            return None
        from agent_knowledge.tasks.navigation import TaskNavigation
        from agent_knowledge.usage.adapter import NavigationReceipt
        navigator = self.usage.navigation_adapter
        require(type(navigator) is TaskNavigation and navigator.catalog is self.catalog and
                navigator.journal is self.journal and navigator.trusted_tasks is self.trust,
                "navigation_binding")
        proof = navigator.resolve_locked(navigation_id, state, cat, context,
            self.trust.stamp(state, cat, context), allow_stale=allow_stale)
        require(type(proof) is NavigationReceipt and proof.task_id == context.task_id and
                proof.navigation_id == navigation_id and any(
                    (row["ref"]["id"], row["ref"]["revision"]) ==
                    (proof.knowledge_id, proof.knowledge_revision) for row in payload["knowledge"]),
                "navigation_binding")
        result = asdict(proof)
        result["nodes"] = list(proof.nodes)
        return result

    def _delivery_events(self, operation_id, payload, context, state, navigation):
        rows = []
        for item in payload["knowledge"]:
            ref = item["ref"]
            receipt_id = str(uuid.uuid5(uuid.UUID(operation_id), canonical(ref).decode()))
            entry = state["entries"][(ref["id"], ref["revision"])]
            nav = navigation if navigation is not None and (
                ref["id"], ref["revision"]) == (navigation["knowledge_id"],
                                                navigation["knowledge_revision"]) else None
            value = {"task_id": context.task_id, "knowledge_id": ref["id"],
                "knowledge_revision": ref["revision"], "mode": "navigation" if nav else "direct",
                "navigation_id": nav["navigation_id"] if nav else None,
                "navigation": {k: nav[k] for k in ("tree_version", "scope_revision", "nodes")} if nav else None,
                "classification": {"ref": digest(canonical({"topic_id": entry["meta"]["topic_id"]})),
                                   "version": state["snapshot"]["generation"]},
                "scope_revision": nav["scope_revision"] if nav else state["policy"]["revision"],
                "control_checkpoint": nav["control_checkpoint"] if nav else state["control_checkpoint"]}
            rows.append(event("delivery", receipt_id, self.usage.ledger.policy["node_id"],
                              self.usage.actor_id, value))
        return rows

    def _progress(self, intent):
        require(digest(canonical(self.usage.ledger.manifest)) == intent["usage_ledger_id"], "store_binding")
        require(intent["task_event"]["actor_id"] == self.usage.actor_id, "id_conflict")
        task = self.usage.ledger.get(intent["task_id"])
        require(task is None or task == intent["task_event"], "id_conflict")
        completed = 0
        for expected in intent["expected_receipts"]:
            row = self.usage.ledger.get(expected["event_id"])
            require(row is None or row == expected, "id_conflict")
            completed += row is not None
        require(task is not None or completed == 0, "id_conflict")
        return {"state": "locally_delivered" if task is not None and
                completed == len(intent["expected_receipts"]) else "pending",
                "completed_receipts": completed, "expected_receipts": len(intent["expected_receipts"]),
                "network_sent": False}

    def deliver(self, delivery_operation_id, workset_operation_id, *, recipient_id, purpose,
                material_ids=None, navigation_id=None):
        identifier(delivery_operation_id)
        material_ids = self._material_ids(material_ids)
        require(self.usage is not None, "usage_adapter_required")
        if navigation_id is not None:
            identifier(navigation_id)
        fingerprint = digest(canonical({"workset_operation_id": workset_operation_id,
            "recipient_id": recipient_id, "purpose": purpose, "material_ids": material_ids,
            "navigation_id": navigation_id}))
        with self._locked():
            state, cat = self._state()
            old = self.journal.get(delivery_operation_id)
            if old:
                require(old["kind"] == "delivery", "id_conflict")
                # Revoke the old task boundary before revealing request conflicts.
                self._load(old["payload"]["workset_operation_id"], state, cat, allow_stale=True)
                require(old["fingerprint"] == fingerprint, "id_conflict")
            payload, context = self._prepare(workset_operation_id, recipient_id, purpose, material_ids,
                                               state, cat, allow_stale=old is not None)
            navigation = self._navigation(navigation_id, state, cat, context, payload, allow_stale=old is not None)
            task = self._task_event(context)
            if old:
                intent = old["payload"]
                require(intent["context_digest"] == self.trust.fingerprint(context), "unavailable")
                require(intent["payload_digest"] == digest(canonical(payload)) and
                        intent["task_event"] == task and intent["navigation_receipt"] == navigation, "id_conflict")
                require(intent["receipt_ids"] == [str(uuid.uuid5(uuid.UUID(delivery_operation_id),
                    canonical(k["ref"]).decode())) for k in payload["knowledge"]], "id_conflict")
            else:
                expected = self._delivery_events(delivery_operation_id, payload, context, state, navigation)
                intent = {"workset_operation_id": workset_operation_id, "task_id": context.task_id,
                    "context_digest": self.trust.fingerprint(context), "payload_digest": digest(canonical(payload)),
                    "receipt_ids": [r["event_id"] for r in expected], "expected_receipts": expected,
                    "task_event": task, "navigation_receipt": navigation,
                    "usage_ledger_id": digest(canonical(self.usage.ledger.manifest))}
                self._progress(intent)
                self.journal.append("delivery", delivery_operation_id, fingerprint, intent)
            self._progress(intent)
            self.usage.ledger.append("task", task["event_id"], task["actor_id"], task["payload"])
            receipts = []
            for expected in intent["expected_receipts"]:
                receipts.append(self.usage.ledger.append("delivery", expected["event_id"],
                    expected["actor_id"], expected["payload"]))
            return {"state": "locally_delivered", "payload": payload, "receipts": receipts,
                    "network_sent": False, "replayed": old is not None}

    def status(self, delivery_operation_id):
        identifier(delivery_operation_id)
        with self._locked():
            state, cat = self._state()
            row = self.journal.get(delivery_operation_id)
            if row is None:
                return {"state": "not_acknowledged"}
            require(row["kind"] == "delivery", "id_conflict")
            intent = row["payload"]
            manifest, context = self._load(intent["workset_operation_id"], state, cat, allow_stale=True)
            require(self.trust.fingerprint(context) == intent["context_digest"], "unavailable")
            require(self.usage is not None, "usage_adapter_required")
            result = self._progress(intent)
            result["workset_freshness"] = ("current" if manifest["snapshot"] ==
                self.trust.stamp(state, cat, context) else "needs_refresh")
            return result
