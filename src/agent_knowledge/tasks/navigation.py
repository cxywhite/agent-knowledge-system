"""Server-recorded category steps and exact leaf selections, without credits.

An open operation ID identifies a path. A select operation ID identifies the
NavigationReceipt consumed by trusted task delivery. Neither operation delivers
a body or writes adoption/delivery events. Public replay requires the complete
current stamp; locked delivery recovery may preserve historical attribution.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
import copy

from agent_knowledge.catalog.contract import reference
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.tasks.context import TrustedTaskContext
from agent_knowledge.tasks.journal import journal_lock_held
from agent_knowledge.usage.adapter import NavigationReceipt
from agent_knowledge.usage.contract import identifier, require

MAX_NODES = 32


class TaskNavigation:
    requires_task_delivery = True

    def __init__(self, catalog, journal, trusted_tasks):
        require(journal.knowledge_store_id == catalog.store.identity["storage_id"], "store_binding")
        require(not journal.root.is_relative_to(catalog.store.root) and
                not catalog.store.root.is_relative_to(journal.root), "store_binding")
        require(trusted_tasks.catalog is catalog, "context_binding")
        self.catalog, self.journal, self.trusted_tasks = catalog, journal, trusted_tasks
        self.store = catalog.store

    @contextmanager
    def _locked(self):
        require(not journal_lock_held(), "lock_order")
        with self.store.locked():
            with self.journal.locked():
                state, cat = self.catalog._state()
                require(not state["snapshot"]["incomplete"], "current_state_unavailable")
                yield state, cat

    def _context(self, task_id, state, cat):
        context = self.trusted_tasks.current(task_id, state, cat)
        return context, self.trusted_tasks.stamp(state, cat, context)

    def _existing(self, operation_id, request):
        row = self.journal.get(operation_id)
        if row is not None:
            require(row["kind"] == "navigation" and
                    row["fingerprint"] == digest(canonical(request)), "id_conflict")
            require(row["payload"].get("request") == request, "id_conflict")
        return row

    def _operation(self, operation_id, action):
        row = self.journal.get(operation_id)
        require(row is not None and row["kind"] == "navigation", "unavailable")
        payload = row["payload"]
        require(set(payload) == {"request", "stamp", "result"} and
                type(payload["request"]) is dict and type(payload["stamp"]) is dict and
                type(payload["result"]) is dict, "navigation_integrity")
        request = payload["request"]
        require(request.get("action") == action, "unavailable")
        fields = ({"action", "task_id", "category_id", "parent_navigation_id"} if action == "open"
                  else {"action", "task_id", "navigation_id", "ref"})
        require(set(request) == fields and row["fingerprint"] == digest(canonical(request)),
                "navigation_integrity")
        return payload

    def _category(self, state, cat, context, category_id):
        row = self.catalog._lookup(state, cat, "category", category_id)
        require(self.trusted_tasks.object_allowed(state, cat, context, row), "unavailable")
        return row

    def _path(self, state, cat, context, stamp, navigation_id):
        # Follow actual saved open operations back to the root, not a supplied
        # vector of category IDs. The journal snapshot stays fixed under lock.
        chain, seen = [], set()
        current = navigation_id
        while current is not None:
            identifier(current)
            require(current not in seen and len(chain) < MAX_NODES, "navigation_integrity")
            seen.add(current)
            payload = self._operation(current, "open")
            request, result = payload["request"], payload["result"]
            require(request["task_id"] == context.task_id and payload["stamp"] == stamp, "unavailable")
            chain.append((current, request, result))
            current = request["parent_navigation_id"]
        nodes, parent_id, previous_op = [], None, None
        for op, request, result in reversed(chain):
            category = self._category(state, cat, context, request["category_id"])
            require(category["definition"]["parent_id"] == parent_id, "unavailable")
            require(request["category_id"] not in nodes, "navigation_integrity")
            nodes.append(request["category_id"])
            expected = dict(stamp, navigation_id=op, task_id=context.task_id, nodes=list(nodes),
                            tree_version=stamp["catalog_revision"], parent_navigation_id=previous_op)
            require(result == expected, "navigation_integrity")
            parent_id, previous_op = request["category_id"], op
        require(bool(chain), "unavailable")
        return copy.deepcopy(chain[0][2])

    def _selection(self, state, cat, context, stamp, operation_id, request):
        path = self._path(state, cat, context, stamp, request["navigation_id"])
        ref = reference(request["ref"])
        self.trusted_tasks.entry(state, cat, context, ref)
        binding = self.catalog._binding(cat, ref)
        require(binding is not None and
                self.trusted_tasks.object_allowed(state, cat, context, binding) and
                binding["definition"]["ref"] == ref and
                binding["definition"]["category_id"] == path["nodes"][-1], "unavailable")
        return NavigationReceipt(operation_id, context.task_id, ref["id"], ref["revision"],
                                 path["tree_version"], stamp["scope_revision"],
                                 stamp["control_checkpoint"], tuple(path["nodes"]))

    @staticmethod
    def _receipt_data(receipt):
        result = asdict(receipt)
        result["nodes"] = list(receipt.nodes)
        return result

    def open(self, operation_id, task_id, category_id, parent_navigation_id=None):
        for value in (operation_id, task_id, category_id):
            identifier(value)
        if parent_navigation_id is not None:
            identifier(parent_navigation_id)
        request = {"action": "open", "task_id": task_id, "category_id": category_id,
                   "parent_navigation_id": parent_navigation_id}
        with self._locked() as (state, cat):
            old = self._existing(operation_id, request)
            context, stamp = self._context(task_id, state, cat)
            if old is not None:
                return self._path(state, cat, context, stamp, operation_id)
            category = self._category(state, cat, context, category_id)
            if parent_navigation_id is None:
                require(category["definition"]["parent_id"] is None, "invalid_navigation")
                nodes = []
            else:
                parent = self._path(state, cat, context, stamp, parent_navigation_id)
                nodes = parent["nodes"]
                require(len(nodes) < MAX_NODES, "navigation_limit")
                require(category["definition"]["parent_id"] == nodes[-1] and category_id not in nodes,
                        "invalid_navigation")
            result = dict(stamp, navigation_id=operation_id, task_id=task_id,
                          nodes=nodes + [category_id], tree_version=stamp["catalog_revision"],
                          parent_navigation_id=parent_navigation_id)
            self.journal.append("navigation", operation_id, digest(canonical(request)),
                                {"request": request, "stamp": stamp, "result": result})
            return copy.deepcopy(result)

    def select(self, operation_id, task_id, navigation_id, ref):
        for value in (operation_id, task_id, navigation_id):
            identifier(value)
        request = {"action": "select", "task_id": task_id, "navigation_id": navigation_id,
                   "ref": reference(ref)}
        with self._locked() as (state, cat):
            old = self._existing(operation_id, request)
            context, stamp = self._context(task_id, state, cat)
            receipt = self._selection(state, cat, context, stamp, operation_id, request)
            result = self._receipt_data(receipt)
            if old is not None:
                saved = self._operation(operation_id, "select")
                require(saved["stamp"] == stamp, "unavailable")
                require(saved["result"] == result, "navigation_integrity")
                return receipt
            self.journal.append("navigation", operation_id, digest(canonical(request)),
                                {"request": request, "stamp": stamp, "result": result})
            return receipt

    def resolve_locked(self, navigation_id, state, cat, context, stamp, *,
                       allow_stale=False) -> NavigationReceipt:
        """Resolve against a current snapshot while both caller locks stay held.

        Acquire the knowledge Store before this journal on the calling thread.
        state, cat and stamp must describe that current catalog snapshot. Only
        recovery of a matching immutable delivery intent may allow_stale; the
        caller validates the full delivery payload. Historical versions never
        replace current trusted context, path visibility or exact leaf checks.
        """
        # Inspect the Store's RLock ownership without acquiring another lock.
        owned = getattr(self.store._thread_lock, "_is_owned", None)
        require(self.store._held and callable(owned) and owned(), "writer_lock_required")
        self.journal._require_lock()
        identifier(navigation_id)
        require(type(allow_stale) is bool, "invalid_navigation")
        require(not state["snapshot"]["incomplete"], "current_state_unavailable")
        require(type(context) is TrustedTaskContext, "untrusted_context")
        current, current_stamp = self._context(context.task_id, state, cat)
        require(self.trusted_tasks.fingerprint(context) == self.trusted_tasks.fingerprint(current)
                and stamp == current_stamp, "unavailable")
        saved = self._operation(navigation_id, "select")
        request, historical_stamp = saved["request"], saved["stamp"]
        require(set(historical_stamp) == set(current_stamp), "navigation_integrity")
        require(request["task_id"] == current.task_id and
                historical_stamp["context_digest"] == current_stamp["context_digest"], "unavailable")
        if not allow_stale:
            require(historical_stamp == current_stamp, "unavailable")
        receipt = self._selection(state, cat, current, historical_stamp, navigation_id, request)
        require(saved["result"] == self._receipt_data(receipt), "navigation_integrity")
        return receipt

    def __call__(self, navigation_id):
        identifier(navigation_id)
        with self._locked() as (state, cat):
            saved = self._operation(navigation_id, "select")
            request = saved["request"]
            context, stamp = self._context(request["task_id"], state, cat)
            return self.resolve_locked(navigation_id, state, cat, context, stamp)
