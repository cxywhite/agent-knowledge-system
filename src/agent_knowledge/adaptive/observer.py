"""Trusted task-bound observations in an independent AdaptiveLedger.

Only trusted registration, browse, acknowledgement, fallback and finish append events.
No knowledge, usage, or operation-journal writes occur here. No caller supplies
cost, completion, feedback, text, tokens, or an authorization override. Character
cost is len(canonical(the actually returned directory).decode('utf-8')).

Lock order is knowledge Store -> OperationJournal -> observer AdaptiveLedger.
Snapshots authorize every registered member, including incomplete tasks, before
returning anything. A revoked member makes the whole scope unavailable; it never
silently disappears from a window. Existing usage is reference material, never
retroactively assigned project, category, task type, or reading cost.
"""
from __future__ import annotations

import copy
import uuid
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace

from agent_knowledge.adaptive.ledger import AdaptiveLedger
from agent_knowledge.catalog.service import Catalog
from agent_knowledge.catalog.contract import reference, ref_key
from agent_knowledge.records.model import logical_name
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.tasks.context import TrustedTasks
from agent_knowledge.tasks.journal import OperationJournal, journal_lock_held
from agent_knowledge.tasks.navigation import TaskNavigation
from agent_knowledge.usage.contract import identifier, require, sha
from agent_knowledge.usage.ledger import UsageLedger
from agent_knowledge.usage.projection import project as usage_project


MEASUREMENT_VERSION = "catalog-json-characters-v1"
MAX_TASKS = 2000
MAX_REFS = 256
_KINDS = {"observer_task", "observer_browse", "observer_result",
          "observer_ack", "observer_fallback", "observer_finish"}
_FIELDS = {
    "observer_task": {"task_id", "scope_id", "scope", "sequence", "context_digest",
                      "authorization_revision", "sources"},
    "observer_browse": {"task_id", "scope_id", "category_id", "category_revision",
                        "context_digest", "stamp"},
    "observer_result": {"task_id", "scope_id", "intent_id", "status", "reading_cost",
                        "payload_digest", "objects", "refs"},
    "observer_ack": {"task_id", "scope_id", "intent_id", "payload_digest", "boundary"},
    "observer_fallback": {"task_id", "scope_id", "source_operation_id", "source_digest"},
    "observer_finish": {"task_id", "scope_id", "context_digest", "source_operations",
                        "observer_operations"},
}


def _scope(value):
    # Shared contract is authored independently; never substitute a local shape
    # that might let an observer invent a new scope interpretation.
    from agent_knowledge.adaptive.contract import scope
    return scope(value)


def _result_id(operation_id):
    return str(uuid.uuid5(uuid.UUID(operation_id), "adaptive-observer-result-v1"))


def _fingerprint(kind, payload):
    return digest(canonical({"kind": kind, "payload": payload}))


def _object_ref(row):
    return {"kind": row["kind"], "id": row["id"], "revision": row["revision"]}


def _source_task(row):
    value = row["payload"]
    return value.get("request", {}).get("task_id") if row["kind"] == "navigation" else value.get("task_id")


class AdaptiveObserver:
    """Install with concrete trusted adapters, not a request-provided callback.

    Create the ledger with purpose='observer', the same knowledge Store ID and
    UsageLedger node ID. model_binding is an installation label; by default it
    is the authenticated Service context's model. Tokens are not implemented.
    finish_task is the trusted task-end signal, not a claim of completeness.
    """
    def __init__(self, catalog, trusted_tasks, usage_ledger, operation_journal,
                 ledger, *, model_binding=None):
        require(isinstance(catalog, Catalog) and type(trusted_tasks) is TrustedTasks
                and type(usage_ledger) is UsageLedger and type(operation_journal) is OperationJournal
                and type(ledger) is AdaptiveLedger, "untrusted_observer_adapter")
        require(trusted_tasks.catalog is catalog, "context_binding")
        self.catalog, self.trust, self.usage = catalog, trusted_tasks, usage_ledger
        self.journal, self.ledger = operation_journal, ledger
        self.service, self.store = catalog.service, catalog.store
        store_id = self.store.identity["storage_id"]
        require(ledger.purpose == "observer" and ledger.knowledge_store_id == store_id
                and operation_journal.knowledge_store_id == store_id
                and usage_ledger.manifest["knowledge_store_id"] == store_id
                and ledger.node_id == usage_ledger.policy["node_id"], "store_binding")
        roots = [self.store.root, ledger.root, operation_journal.root, usage_ledger.root]
        require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                    for i, left in enumerate(roots) for right in roots[i + 1:]), "store_binding")
        require(self.service.context.caller == self.store.initial_policy["owner"] == ledger.manifest["owner"],
                "unavailable")
        self.model_binding = logical_name(model_binding or self.service.context.model)
        self.sources = {"journal_store_id": operation_journal.store.identity["storage_id"],
                        "usage_manifest_digest": digest(canonical(usage_ledger.manifest)),
                        "model": self.service.context.model}
        self.navigator = TaskNavigation(catalog, operation_journal, trusted_tasks)

    @contextmanager
    def _locked(self):
        require(not journal_lock_held() and not self.ledger.store._held, "lock_order")
        with self.store.locked():
            state, cat = self.catalog._state()
            self.service._profile(state)
            require(not state["snapshot"]["incomplete"], "unavailable")
            with self.journal.locked(), self.ledger.locked():
                yield state, cat

    def _events(self):
        rows = self.ledger.records()
        tasks, counts, operations, finishes, acknowledged = {}, {}, {}, {}, set()
        for row in rows:
            kind, value = row["kind"], row["payload"]
            require(kind in _KINDS and type(value) is dict and set(value) == _FIELDS[kind],
                    "observer_integrity")
            identifier(value["task_id"])
            sha(value["scope_id"])
            key = (value["task_id"], value["scope_id"])
            require(row["fingerprint"] == _fingerprint(kind, value), "observer_integrity")
            if kind == "observer_task":
                scoped = _scope(value["scope"])
                require(scoped == value["scope"] and digest(canonical(scoped)) == value["scope_id"]
                        and value["sources"] == self.sources, "observer_integrity")
                require(key not in tasks and type(value["sequence"]) is int,
                        "observer_integrity")
                counts[value["scope_id"]] = counts.get(value["scope_id"], 0) + 1
                require(value["sequence"] == counts[value["scope_id"]] <= MAX_TASKS,
                        "observer_integrity")
                sha(value["context_digest"]); sha(value["authorization_revision"])
                tasks[key] = row
            else:
                task = tasks.get(key)
                require(task is not None and task["payload"]["scope_id"] == value["scope_id"],
                        "observer_integrity")
                if key in finishes:
                    require(kind in {"observer_result", "observer_ack"} and
                            value["intent_id"] in finishes[key]["observer_operations"],
                            "observer_integrity")
                if kind == "observer_browse":
                    identifier(value["category_id"])
                    for name in ("category_revision", "context_digest", "stamp"):
                        sha(value[name])
                elif kind == "observer_result":
                    identifier(value["intent_id"])
                    intent = operations.get(value["intent_id"])
                    require(intent is not None and intent["kind"] == "observer_browse"
                            and intent["payload"]["task_id"] == value["task_id"]
                            and intent["payload"]["scope_id"] == value["scope_id"]
                            and row["operation_id"] == _result_id(value["intent_id"]), "observer_integrity")
                    require(value["status"] in {"prepared", "delivered", "unavailable"}, "observer_integrity")
                    if value["status"] in {"prepared", "delivered"}:
                        require(type(value["reading_cost"]) is int and value["reading_cost"] >= 0,
                                "observer_integrity")
                        sha(value["payload_digest"])
                    else:
                        require(value["reading_cost"] is None and value["payload_digest"] is None
                                and value["objects"] == [] and value["refs"] == [], "observer_integrity")
                    require(type(value["objects"]) is list and len(value["objects"]) <= 2048
                            and type(value["refs"]) is list and len(value["refs"]) <= MAX_REFS,
                            "observer_integrity")
                    for obj in value["objects"]:
                        require(type(obj) is dict and set(obj) == {"kind", "id", "revision"}
                                and obj["kind"] in {"category", "project", "binding"}, "observer_integrity")
                        identifier(obj["id"]); sha(obj["revision"])
                    for ref in value["refs"]:
                        reference(ref)
                elif kind == "observer_ack":
                    identifier(value["intent_id"]); sha(value["payload_digest"])
                    result = operations.get(_result_id(value["intent_id"]))
                    require(result is not None and result["kind"] == "observer_result"
                            and result["payload"]["status"] in {"prepared", "delivered"}
                            and result["payload"]["task_id"] == value["task_id"]
                            and result["payload"]["scope_id"] == value["scope_id"]
                            and result["payload"]["payload_digest"] == value["payload_digest"]
                            and value["boundary"] == "local_delivery_boundary"
                            and value["intent_id"] not in acknowledged, "observer_integrity")
                    acknowledged.add(value["intent_id"])
                elif kind == "observer_fallback":
                    identifier(value["source_operation_id"]); sha(value["source_digest"])
                elif kind == "observer_finish":
                    sha(value["context_digest"])
                    for name in ("source_operations", "observer_operations"):
                        require(type(value[name]) is list and len(value[name]) <= 4096,
                                "observer_integrity")
                        for op in value[name]:
                            identifier(op)
                        require(value[name] == sorted(set(value[name])), "observer_integrity")
                    require(value["observer_operations"] == sorted(
                        op for op, previous in operations.items()
                        if (previous["payload"]["task_id"], previous["payload"]["scope_id"]) == key),
                        "observer_integrity")
                    finishes[key] = value
            operations[row["operation_id"]] = row
        return rows, tasks

    def _append(self, kind, operation_id, value):
        return self.ledger.append(kind, identifier(operation_id), _fingerprint(kind, value), value)

    def _task(self, task_id, state, cat, tasks, scope_id=None):
        identifier(task_id)
        if scope_id is not None:
            sha(scope_id)
        matches = [row for (task, scope), row in tasks.items()
                   if task == task_id and (scope_id is None or scope == scope_id)]
        require(len(matches) == 1, "observer_scope_required" if len(matches) > 1 else "unavailable")
        saved = matches[0]
        value = saved["payload"]
        context = self.trust.current(task_id, state, cat)
        scoped = value["scope"]
        require(self.trust.fingerprint(context) == value["context_digest"]
                and context.authorization_revision == value["authorization_revision"]
                and context.project_id == scoped["project_id"] and context.task_type == scoped["task_type"]
                and context.data_kind == scoped["data_kind"] and scoped["model_binding"] == self.model_binding
                and scoped["knowledge_space"] == cat["space"] and scoped["node_id"] == self.ledger.node_id,
                "unavailable")
        row = self.catalog._lookup(state, cat, "category", scoped["category_id"], scoped["category_revision"])
        require(self.trust.object_allowed(state, cat, context, row), "unavailable")
        current = self.catalog._lookup(state, cat, "category", scoped["category_id"])
        require(current["revision"] == scoped["category_revision"] and
                self.trust.object_allowed(state, cat, context, current), "unavailable")
        return value, context

    def _operations(self, task_id):
        # OperationJournal validates all envelopes under this lock. Its public
        # API has no iterator; read the verified Store event projection, not a
        # directory scan or a second knowledge read.
        self.journal._require_lock()
        result = []
        for row in self.journal.store.snapshot()["events"]:
            event = row["event"]
            if event["type"] == "task_journal_operation":
                record = event["record"]
                if _source_task(record) == task_id:
                    result.append(copy.deepcopy(record))
        return result

    def _closure(self, state, cat, context, refs):
        pending, seen = list(refs), set()
        while pending:
            ref = reference(pending.pop())
            key = ref_key(ref)
            if key in seen:
                continue
            seen.add(key)
            require(len(seen) <= MAX_REFS, "unavailable")
            self.trust.entry(state, cat, context, ref)
            binding = self.catalog._binding(cat, ref)
            if binding:
                require(self.trust.object_allowed(state, cat, context, binding), "unavailable")
                pending.extend(binding["definition"]["required_refs"])
        return [dict(zip(("knowledge_space", "id", "revision"), key)) for key in sorted(seen)]

    def _authorize_result(self, state, cat, context, value):
        for obj in value["objects"]:
            row = self.catalog._lookup(state, cat, obj["kind"], obj["id"], obj["revision"])
            require(self.trust.object_allowed(state, cat, context, row), "unavailable")
            current = self.catalog._lookup(state, cat, obj["kind"], obj["id"])
            require(self.trust.object_allowed(state, cat, context, current), "unavailable")
        self._closure(state, cat, context, value["refs"])

    @staticmethod
    def _open(rows, task_id, scope_id):
        require(not any(row["kind"] == "observer_finish" and row["payload"]["task_id"] == task_id
                        and row["payload"]["scope_id"] == scope_id
                        for row in rows), "observer_task_finished")

    def register_task(self, operation_id, task_id, category_id):
        """Enroll a fresh trusted task before any task navigation or delivery."""
        for value in (operation_id, task_id, category_id):
            identifier(value)
        with self._locked() as (state, cat):
            rows, tasks = self._events()
            context = self.trust.current(task_id, state, cat)
            category = self.catalog._lookup(state, cat, "category", category_id)
            require(self.trust.object_allowed(state, cat, context, category), "unavailable")
            old = self.ledger.get(operation_id)
            if old:
                require(old["kind"] == "observer_task" and old["payload"]["task_id"] == task_id
                        and old["payload"]["scope"]["category_id"] == category_id, "id_conflict")
                self._task(task_id, state, cat, tasks, old["payload"]["scope_id"])
                return copy.deepcopy(old["payload"])
            require(not any(row["payload"]["task_id"] == task_id and row["kind"] != "observer_task"
                            for row in rows), "observer_registration_required_first")
            require(all(row["payload"]["context_digest"] == self.trust.fingerprint(context)
                        for (registered_task, _), row in tasks.items() if registered_task == task_id),
                    "unavailable")
            require(not self._operations(task_id) and not any(
                row["payload"].get("task_id") == task_id for row in self.usage.records()),
                "observer_registration_required_first")
            scoped = _scope({"node_id": self.ledger.node_id, "knowledge_space": cat["space"],
                "category_id": category_id, "category_revision": category["revision"],
                "project_id": context.project_id, "task_type": context.task_type,
                "model_binding": self.model_binding, "measurement_version": MEASUREMENT_VERSION,
                "cost_unit": "characters", "data_kind": context.data_kind})
            scope_id = digest(canonical(scoped))
            require((task_id, scope_id) not in tasks, "observer_task_already_registered")
            require(all(row["payload"]["authorization_revision"] == context.authorization_revision
                        for row in tasks.values() if row["payload"]["scope_id"] == scope_id),
                    "observer_scope_authorization_mismatch")
            sequence = 1 + sum(row["payload"]["scope_id"] == scope_id for row in tasks.values())
            require(sequence <= MAX_TASKS, "observer_capacity")
            value = {"task_id": task_id, "scope_id": scope_id, "scope": scoped, "sequence": sequence,
                     "context_digest": self.trust.fingerprint(context),
                     "authorization_revision": context.authorization_revision, "sources": self.sources}
            self._append("observer_task", operation_id, value)
            return copy.deepcopy(value)

    def _directory(self, state, cat, context, category_id):
        # Run the real Catalog browse implementation on this exact authorized
        # snapshot. Only its lock/read boundary is replaced, never its payload
        # or cost calculation. Task filtering strengthens the Service boundary.
        reader = copy.copy(self.catalog)
        reader.store = SimpleNamespace(locked=nullcontext)
        reader._state = lambda: (state, cat)
        reader._visible = lambda s, c, row, trail=(): (
            self.catalog._visible(s, c, row, trail) and self.trust.object_allowed(s, c, context, row))
        reader._entry = lambda s, c, ref: self.trust.entry(s, c, context, ref)
        result = reader.browse(category_id)
        refs = [item["ref"] for item in result["members"]]
        objects = [_object_ref(result["category"])]
        objects.extend({"kind": "category", "id": row["id"], "revision": row["revision"]}
                       for row in result["children"] + result.get("redirects", []))
        for route in result.get("leaf_redirects", []):
            refs.append(route["source"])
            refs.extend(row["ref"] for row in route["targets"])
        refs = self._closure(state, cat, context, refs)
        return result, objects, refs

    def browse(self, operation_id, task_id, category_id=None, *, scope_id=None):
        """Prepare a directory; only a trusted receiver acknowledgement counts it.

        A durable intent precedes the read. A failed read is retained; an unknown
        intent can only finish against its original exact stamp. A saved result
        is replayed only if its exact payload can be regenerated under current
        authority. Retransmission never accrues additional characters.
        """
        identifier(operation_id); identifier(task_id)
        if category_id is not None:
            identifier(category_id)
        with self._locked() as (state, cat):
            rows, tasks = self._events()
            saved, context = self._task(task_id, state, cat, tasks, scope_id)
            category_id = category_id or saved["scope"]["category_id"]
            existing = self.ledger.get(operation_id)
            if existing:
                require(existing["kind"] == "observer_browse" and
                        existing["payload"]["task_id"] == task_id and
                        existing["payload"]["scope_id"] == saved["scope_id"] and
                        existing["payload"]["category_id"] == category_id, "id_conflict")
                result = self.ledger.get(_result_id(operation_id))
                if result:
                    self._authorize_result(state, cat, context, result["payload"])
                    payload = None
                    if result["payload"]["status"] in {"prepared", "delivered"}:
                        try:
                            payload, _, _ = self._directory(state, cat, context, category_id)
                            require(digest(canonical(payload)) == result["payload"]["payload_digest"],
                                    "delivery_unknown")
                        except (KBError, KeyError, TypeError, ValueError):
                            raise KBError("delivery_unknown") from None
                    return {"receipt": copy.deepcopy(result["payload"]),
                            "result": copy.deepcopy(payload), "replayed": True}
            if not existing:
                self._open(rows, task_id, saved["scope_id"])
            root = self.catalog._lookup(state, cat, "category", saved["scope"]["category_id"])
            require(root["revision"] == saved["scope"]["category_revision"], "unavailable")
            category = self.catalog._lookup(state, cat, "category", category_id)
            cursor, seen = category, set()
            while cursor["id"] != root["id"]:
                require(cursor["id"] not in seen and len(seen) < 64
                        and cursor["definition"]["parent_id"] is not None, "unavailable")
                seen.add(cursor["id"])
                require(self.trust.object_allowed(state, cat, context, cursor), "unavailable")
                cursor = self.catalog._lookup(state, cat, "category", cursor["definition"]["parent_id"])
            require(self.trust.object_allowed(state, cat, context, category), "unavailable")
            value = {"task_id": task_id, "scope_id": saved["scope_id"], "category_id": category_id,
                     "category_revision": category["revision"], "context_digest": saved["context_digest"],
                     "stamp": digest(canonical(self.trust.stamp(state, cat, context)))}
            if existing:
                require(existing["payload"] == value, "unavailable")
            else:
                self._append("observer_browse", operation_id, value)
            try:
                payload, objects, refs = self._directory(state, cat, context, category_id)
            except (KBError, KeyError, TypeError, ValueError):
                failure = {"task_id": task_id, "scope_id": saved["scope_id"], "intent_id": operation_id,
                           "status": "unavailable", "reading_cost": None, "payload_digest": None,
                           "objects": [], "refs": []}
                self._append("observer_result", _result_id(operation_id), failure)
                raise KBError("unavailable") from None
            receipt = {"task_id": task_id, "scope_id": saved["scope_id"], "intent_id": operation_id,
                       "status": "prepared", "reading_cost": len(canonical(payload).decode("utf-8")),
                       "payload_digest": digest(canonical(payload)), "objects": objects, "refs": refs}
            self._append("observer_result", _result_id(operation_id), receipt)
            return {"receipt": copy.deepcopy(receipt), "result": copy.deepcopy(payload), "replayed": False}

    def acknowledge_browse(self, operation_id, task_id, browse_operation_id, payload_digest, *, scope_id=None):
        """Installed receiver confirms its durable, readable full directory payload.

        Call only after persisting and reading back the actual returned result;
        calculate its canonical digest locally. This records local_delivery_boundary,
        not user consumption. Never expose this method as a model/request claim.
        It accepts no arbitrary text, cost or completeness assertion. An original
        prepared read may be reconciled after finish, preserving its sequence.
        """
        for value in (operation_id, task_id, browse_operation_id):
            identifier(value)
        sha(payload_digest)
        with self._locked() as (state, cat):
            rows, tasks = self._events()
            saved, context = self._task(task_id, state, cat, tasks, scope_id)
            result = self.ledger.get(_result_id(browse_operation_id))
            require(result is not None and result["kind"] == "observer_result"
                    and result["payload"]["task_id"] == task_id
                    and result["payload"]["scope_id"] == saved["scope_id"]
                    and result["payload"]["status"] in {"prepared", "delivered"}
                    and result["payload"]["payload_digest"] == payload_digest, "delivery_unknown")
            self._authorize_result(state, cat, context, result["payload"])
            value = {"task_id": task_id, "scope_id": saved["scope_id"],
                     "intent_id": browse_operation_id, "payload_digest": payload_digest,
                     "boundary": "local_delivery_boundary"}
            old = self.ledger.get(operation_id)
            if old:
                require(old["kind"] == "observer_ack" and old["payload"] == value, "id_conflict")
                return copy.deepcopy(value)
            require(not any(row["kind"] == "observer_ack" and
                            row["payload"]["intent_id"] == browse_operation_id for row in rows),
                    "observer_ack_already_recorded")
            self._append("observer_ack", operation_id, value)
            return copy.deepcopy(value)

    def _workset(self, row, state, cat, context):
        require(row is not None and row["kind"] == "workset", "unavailable")
        value = row["payload"]
        require(value["task_id"] == context.task_id and value["project_id"] == context.project_id
                and value["task_type"] == context.task_type
                and value["snapshot"]["context_digest"] == self.trust.fingerprint(context)
                and value["revision"] == digest(canonical({k: v for k, v in value.items() if k != "revision"})),
                "unavailable")
        self._closure(state, cat, context, [item["ref"] for item in value["selected"]])
        return value

    def record_fallback(self, operation_id, task_id, source_operation_id, *, scope_id=None):
        """Bind an actual full-index workset; no caller-supplied fallback bool."""
        for value in (operation_id, task_id, source_operation_id):
            identifier(value)
        with self._locked() as (state, cat):
            rows, tasks = self._events()
            saved, context = self._task(task_id, state, cat, tasks, scope_id)
            source = self.journal.get(source_operation_id)
            workset = self._workset(source, state, cat, context)
            require(workset["discovery"]["method"] == "full_authorized_index", "fallback_source_required")
            value = {"task_id": task_id, "scope_id": saved["scope_id"],
                     "source_operation_id": source_operation_id, "source_digest": digest(canonical(source))}
            old = self.ledger.get(operation_id)
            if old:
                require(old["kind"] == "observer_fallback" and old["payload"] == value, "id_conflict")
                return copy.deepcopy(value)
            self._open(rows, task_id, saved["scope_id"])
            self._append("observer_fallback", operation_id, value)
            return copy.deepcopy(value)

    def _usage_rows(self, task_id, all_rows):
        selected = {row["event_id"]: row for row in all_rows
                    if row["payload"].get("task_id") == task_id or
                    row["payload"].get("replacement", {}).get("task_id") == task_id}
        changed = True
        while changed:
            changed = False
            for row in all_rows:
                value = row["payload"]
                if row["event_id"] not in selected and (
                    value.get("target_event_id") in selected or value.get("root_event_id") in selected):
                    selected[row["event_id"]] = row
                    changed = True
        return [selected[key] for key in sorted(selected)]

    def _sources(self, task_id, state, cat, context, all_usage):
        operations = self._operations(task_id)
        usage = self._usage_rows(task_id, all_usage)
        by_usage = {row["event_id"]: row for row in usage}
        complete, fulltext, expected_ids = True, set(), set()
        context_digest = self.trust.fingerprint(context)
        for row in operations:
            value = row["payload"]
            if row["kind"] == "workset":
                workset = self._workset(row, state, cat, context)
                if workset["discovery"]["method"] == "full_authorized_index":
                    fulltext.add(row["operation_id"])
                    complete &= workset["discovery"]["coverage_status"] == "complete"
            elif row["kind"] == "navigation":
                require(value["stamp"]["context_digest"] == context_digest, "unavailable")
                request = value["request"]
                if request["action"] == "open":
                    self.navigator._path(state, cat, context, value["stamp"], row["operation_id"])
                else:
                    proof = self.navigator._selection(state, cat, context, value["stamp"],
                                                      row["operation_id"], request)
                    require(self.navigator._receipt_data(proof) == value["result"], "unavailable")
            elif row["kind"] == "delivery":
                require(value["context_digest"] == context_digest and
                        value["usage_ledger_id"] == digest(canonical(self.usage.manifest)), "unavailable")
                self._workset(self.journal.get(value["workset_operation_id"]), state, cat, context)
                task_event = value["task_event"]
                require(task_event["event_id"] == task_id and
                        task_event["payload"]["data_kind"] == context.data_kind, "unavailable")
                complete &= by_usage.get(task_id) == task_event
                require(value["receipt_ids"] == [item["event_id"] for item in value["expected_receipts"]],
                        "unavailable")
                for expected in value["expected_receipts"]:
                    require(expected["payload"]["task_id"] == task_id, "unavailable")
                    actual = by_usage.get(expected["event_id"])
                    require(actual is None or actual == expected, "unavailable")
                    complete &= actual is not None
                    expected_ids.add(expected["event_id"])
                if value["navigation_receipt"] is not None:
                    nav = value["navigation_receipt"]
                    source = self.journal.get(nav["navigation_id"])
                    require(source is not None and source["kind"] == "navigation"
                            and source["payload"]["result"] == nav, "unavailable")
        for row in usage:
            value = row["payload"].get("replacement", row["payload"])
            if value.get("knowledge_id") is not None:
                self._closure(state, cat, context, [{"knowledge_space": cat["space"],
                    "id": value["knowledge_id"], "revision": value["knowledge_revision"]}])
            if row["kind"] == "task":
                require(row["actor_id"] == self.usage.policy["owner_actor_id"]
                        and value["data_kind"] == context.data_kind, "unavailable")
            if row["kind"] == "delivery" and row["event_id"] not in expected_ids:
                complete = False  # Old/unbound delivery is never invented into coverage.
            if row["kind"] == "search":
                complete = False  # An uninstrumented query cannot assert no fallback.
        projection = usage_project(usage, self.usage.policy)
        values = set()
        for row in usage:
            status = projection["event_states"][row["event_id"]]["state"]
            if status == "conflicted":
                values.add("conflicted")
            elif row["kind"] in {"adoption", "correction"} and status == "effective":
                values.add("adopted")
            elif row["kind"] == "assessment" and status == "accepted":
                values.add(row["payload"]["assessment"])
            elif row["kind"] in {"adoption", "correction", "assessment"} and status in {
                    "pending_reference", "rejected", "unlinked"}:
                values.add("unknown")
        feedback = ("conflicted" if "conflicted" in values or {"adopted", "not_used"} <= values
                    else "unknown" if "unknown" in values else next(iter(values)) if values else "absent")
        return operations, usage, bool(complete), fulltext, feedback

    def finish_task(self, operation_id, task_id, *, scope_id=None):
        """Record an explicit trusted end; missing receipts remain incomplete."""
        identifier(operation_id); identifier(task_id)
        with self._locked() as (state, cat):
            rows, tasks = self._events()
            saved, context = self._task(task_id, state, cat, tasks, scope_id)
            old = self.ledger.get(operation_id)
            if old:
                require(old["kind"] == "observer_finish" and old["payload"]["task_id"] == task_id
                        and old["payload"]["scope_id"] == saved["scope_id"],
                        "id_conflict")
                self._sources(task_id, state, cat, context, self.usage.records())
                return copy.deepcopy(old["payload"])
            self._open(rows, task_id, saved["scope_id"])
            operations, _, _, _, _ = self._sources(task_id, state, cat, context, self.usage.records())
            value = {"task_id": task_id, "scope_id": saved["scope_id"],
                     "context_digest": saved["context_digest"],
                     "source_operations": sorted(row["operation_id"] for row in operations),
                     "observer_operations": sorted(row["operation_id"] for row in rows
                                                   if row["payload"]["task_id"] == task_id
                                                   and row["payload"]["scope_id"] == saved["scope_id"])}
            self._append("observer_finish", operation_id, value)
            return copy.deepcopy(value)

    def snapshot(self, scope_id):
        """Read the entire authorized scope or return only KBError('unavailable')."""
        sha(scope_id)
        try:
            with self._locked() as (state, cat):
                events, tasks = self._events()
                selected = [row for row in tasks.values() if row["payload"]["scope_id"] == scope_id]
                require(bool(selected), "unavailable")
                usage_rows = self.usage.records()
                output, evidence, authorizations = [], [], set()
                for registered in selected:
                    saved, context = self._task(registered["payload"]["task_id"], state, cat, tasks, scope_id)
                    task_id = context.task_id
                    rows = [row for row in events if row["payload"]["task_id"] == task_id
                            and row["payload"]["scope_id"] == scope_id]
                    operations, usage, sources_ok, fulltext, feedback = self._sources(
                        task_id, state, cat, context, usage_rows)
                    browses = {row["operation_id"] for row in rows if row["kind"] == "observer_browse"}
                    results = [row["payload"] for row in rows if row["kind"] == "observer_result"]
                    for result in results:
                        self._authorize_result(state, cat, context, result)
                    finish = next((row for row in rows if row["kind"] == "observer_finish"), None)
                    fallback = [row["payload"] for row in rows if row["kind"] == "observer_fallback"]
                    marked = set()
                    for row in fallback:
                        source = self.journal.get(row["source_operation_id"])
                        require(source is not None and digest(canonical(source)) == row["source_digest"],
                                "unavailable")
                        require(row["source_operation_id"] in fulltext, "unavailable")
                        marked.add(row["source_operation_id"])
                    acknowledged = {row["payload"]["intent_id"] for row in rows if row["kind"] == "observer_ack"}
                    measured = (bool(browses) and browses == {row["intent_id"] for row in results}
                                and browses == acknowledged
                                and all(row["status"] in {"prepared", "delivered"} for row in results))
                    ended = finish is not None and finish["payload"]["source_operations"] == sorted(
                        row["operation_id"] for row in operations)
                    complete = bool(ended and measured and sources_ok and marked == fulltext)
                    output.append({"task_id": task_id, "sequence": saved["sequence"], "complete": complete,
                        "reading_cost": sum(row["reading_cost"] for row in results) if measured else None,
                        "fallback": bool(marked) if marked else False if complete else None,
                        "feedback": feedback})
                    evidence.append({"events": rows,
                        "operations": [{"id": row["operation_id"], "digest": digest(canonical(row))}
                                       for row in operations],
                        "usage": [{"id": row["event_id"], "digest": digest(canonical(row))} for row in usage]})
                    authorizations.add(context.authorization_revision)
                require(len(authorizations) == 1, "unavailable")
                from agent_knowledge.adaptive.contract import ObservationSnapshot, snapshot
                value = ObservationSnapshot(scope=copy.deepcopy(selected[0]["payload"]["scope"]),
                    rows=tuple(copy.deepcopy(output)), knowledge_generation=state["content_generation"],
                    control_checkpoint=state["control_checkpoint"],
                    authorization_revision=digest(canonical({"policy": state["policy"],
                        "scope_id": scope_id, "authorization_revisions": sorted(authorizations)})),
                    source_revision=digest(canonical(evidence)))
                snapshot(value)  # Shared contract, including strict rows and sequence.
                return value
        except (KBError, KeyError, TypeError, ValueError):
            raise KBError("unavailable") from None

    __call__ = snapshot
