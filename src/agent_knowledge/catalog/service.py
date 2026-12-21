"""Local candidate taxonomy, stable projects and revision-bound reference views.

No production classification, policy, body, index or usage event is modified.
The existing Store serializes candidate events with knowledge and control reads.
The in-process adapter is trusted; it is not a multi-principal server boundary.
"""
from __future__ import annotations

import copy
import uuid

from agent_knowledge.search.assess import assess, validate_response
from agent_knowledge.catalog.contract import (SCHEMA, KINDS_CATALOG, MAX_OBJECTS, MAX_HISTORY, MAX_DEPTH, MAX_DEPENDENCIES,
    require, plain, sha, reference, ref_key, definition, scope, object_links)
from agent_knowledge.records.metadata_audit import actor_for, create_audit, validate_audit
from agent_knowledge.records.model import valid_id, request_id, logical_name
from agent_knowledge.storage.safeio import KBError, canonical, digest


class Catalog:
    def __init__(self, service):
        self.service, self.store = service, service.store

    @staticmethod
    def capabilities():
        return {"schema": SCHEMA, "stage": "candidate", "mode": "single-owner-local",
                "writes": "explicit-owner-candidates", "production_classification": False,
                "network": False, "model_calls": False, "execution_authorized": False,
                "cross_space_mapping": False, "view_selection": "direct-category-and-associated-project",
                "worksets": False, "trusted_review_publication": False}

    def _owner(self, state):
        self.service._profile(state, "write")
        require(self.service.context.caller == self.store.initial_policy["owner"] == state["policy"]["owner"],
                "unavailable")

    def _state(self):
        state = self.service._state()
        self.service._profile(state)
        cat = {"space": None, "objects": {}, "history": {}, "operations": {}, "generation": None}
        for row in state["snapshot"]["events"]:
            event = row["event"]
            if event["type"] == "publication_activate" and "maintenance" in event:
                from agent_knowledge.structure.projection import maintenance_from_event, project_catalog
                cat = project_catalog(cat, maintenance_from_event(event), row["commit"], event["proposal_id"])
                continue
            if event["type"] not in {"catalog_init", "catalog_change"}:
                continue
            require(event.get("schema") == SCHEMA, "unsupported_catalog")
            if event["type"] == "catalog_init":
                require(cat["space"] is None, "catalog_integrity")
                cat["space"] = valid_id(event["knowledge_space"])
            elif event.get("record") is not None:
                record = event["record"]
                require(record["revision"] == digest(canonical({k: v for k, v in record.items() if k != "revision"})),
                        "catalog_integrity")
                validate_audit(record["audit"])
                key = (record["kind"], record["id"])
                old = cat["objects"].get(key)
                require(record["parent_revision"] == (old["revision"] if old else None), "catalog_integrity")
                cat["objects"][key] = record
                cat["history"][(*key, record["revision"])] = record
            op = event["operation_id"]
            require(op not in cat["operations"], "catalog_integrity")
            cat["operations"][op] = event
            cat["generation"] = row["commit"]
        require(len(cat["history"]) <= MAX_HISTORY, "catalog_capacity")
        return state, cat

    def _entry(self, state, cat, ref):
        ref = reference(ref)
        require(ref["knowledge_space"] == cat["space"], "unavailable")
        entry = state["entries"].get((ref["id"], ref["revision"]))
        require(entry is not None and self.service._visible(state, entry), "unavailable")
        # A historical revision must not bypass the current entity's boundary.
        require(all(self.service._visible(state, state["entries"][(ref["id"], rev)])
                    for rev in state["heads"].get(ref["id"], [])), "unavailable")
        return entry

    def _visible(self, state, cat, record, trail=()):
        key = (record["kind"], record["id"])
        # Wrapper objects do not consume the category-tree depth allowance.
        if (key in trail or len(trail) >= MAX_DEPTH + 4
                or (record["kind"] == "category" and sum(k[0] == "category" for k in trail) >= MAX_DEPTH)):
            return False
        current = cat["objects"].get(key)
        if (not current or not self.service._visible(state, record)
                or not self.service._visible(state, current)):
            return False
        # Historical definitions cannot bypass the current semantic boundary.
        historical = record["revision"] != current["revision"]
        if historical and not self._visible(state, cat, current):
            return False
        if record["kind"] == "binding":
            try:
                self._entry(state, cat, record["definition"]["ref"])
            except KBError as error:
                if error.code != "unavailable":
                    raise
                return False
        for target in object_links(record["kind"], record["definition"]):
            linked = cat["objects"].get(target)
            # Validate historical endpoints against independent current paths;
            # mixing generations invents cycles after legitimate parent swaps.
            next_trail = () if historical else (*trail, key)
            if not linked or not self._visible(state, cat, linked, next_trail):
                return False
        return True

    def _lookup(self, state, cat, kind, object_id, revision=None):
        require(type(kind) is str and kind in KINDS_CATALOG)
        valid_id(object_id)
        if revision is not None:
            sha(revision)
        row = (cat["history"].get((kind, object_id, revision)) if revision else
               cat["objects"].get((kind, object_id)))
        require(row is not None and self._visible(state, cat, row), "unavailable")
        return row

    def _binding(self, cat, ref):
        key = ref_key(ref)
        return next((row for (kind, _), row in cat["objects"].items()
                     if kind == "binding" and ref_key(row["definition"]["ref"]) == key), None)

    def _dependencies_available(self, state, cat, ref, seen=None):
        seen = set() if seen is None else seen
        key = ref_key(ref)
        if key in seen:
            return True
        if len(seen) >= MAX_DEPENDENCIES:
            return False
        seen.add(key)
        try:
            self._entry(state, cat, ref)
        except KBError as error:
            if error.code != "unavailable":
                raise
            return False
        binding = self._binding(cat, ref)
        if binding:
            if not self._visible(state, cat, binding):
                return False
            return all(self._dependencies_available(state, cat, child, seen)
                       for child in binding["definition"]["required_refs"])
        return True

    def _receipt(self, state, cat, event):
        self._owner(state)
        result = event["result"]
        if "kind" in result:
            row = self._lookup(state, cat, result["kind"], result["id"], result["revision"])
            if row["kind"] == "binding":
                require(self._dependencies_available(state, cat, row["definition"]["ref"]), "unavailable")
                require(all(self._dependencies_available(state, cat, ref)
                            for ref in row["definition"]["required_refs"]), "unavailable")
        return copy.deepcopy(result)

    def initialize(self, operation_id):
        request_id(operation_id)
        fingerprint = digest(canonical({"action": "initialize"}))
        with self.store.locked():
            state, cat = self._state()
            self._owner(state)
            old = cat["operations"].get(operation_id)
            if old:
                require(old["fingerprint"] == fingerprint, "id_conflict")
                return self._receipt(state, cat, old)
            require(cat["space"] is None, "already_initialized")
            space = str(uuid.uuid4())
            result = {"state": "initialized", "knowledge_space": space}
            self.store.append({"type": "catalog_init", "schema": SCHEMA, "knowledge_space": space,
                               "operation_id": operation_id, "fingerprint": fingerprint, "result": result})
            return result

    def _validate_graph(self, state, cat, record):
        kind, data = record["kind"], record["definition"]
        for target in object_links(kind, data):
            self._lookup(state, cat, *target)
        if kind == "binding":
            self._entry(state, cat, data["ref"])
            for ref in data["required_refs"]:
                self._entry(state, cat, ref)
        for key, other in cat["objects"].items():
            if key == (kind, record["id"]):
                continue
            if kind == "mapping" and key[0] == kind:
                d = other["definition"]
                require((d["node_id"], d["local_alias"]) != (data["node_id"], data["local_alias"]), "mapping_conflict")
            if kind == "binding" and key[0] == kind:
                require(ref_key(other["definition"]["ref"]) != ref_key(data["ref"]), "binding_conflict")
        # Validate every affected descendant as well as the newly changed node.
        candidates = dict(cat["objects"])
        candidates[(kind, record["id"])] = record
        for (target_kind, object_id), row in candidates.items():
            if target_kind != "category":
                continue
            seen = set()
            while row:
                require(row["id"] not in seen and len(seen) < MAX_DEPTH, "category_cycle_or_limit")
                seen.add(row["id"])
                parent = row["definition"]["parent_id"]
                row = candidates.get(("category", parent)) if parent else None
        if kind == "binding":
            self._validate_dependency_budget(candidates)

    @staticmethod
    def _validate_dependency_budget(candidates):
        graph = {ref_key(row["definition"]["ref"]): [ref_key(ref) for ref in row["definition"]["required_refs"]]
                 for (kind, _), row in candidates.items() if kind == "binding"}
        # A child's edit can expand an existing ancestor: validate every root.
        for root in graph:
            pending, seen = [root], set()
            while pending:
                key = pending.pop()
                if key in seen:
                    continue
                seen.add(key)
                require(len(seen) <= MAX_DEPENDENCIES, "dependency_limit")
                pending.extend(graph.get(key, []))

    def put(self, request):
        request = plain(request)
        allowed = {"operation_id", "kind", "id", "base_revision", "definition", "scope", "actor_claim"}
        require(type(request) is dict and not set(request) - allowed
                and {"operation_id", "kind", "id", "base_revision", "definition"} <= request.keys())
        op, kind, object_id = request_id(request["operation_id"]), request["kind"], valid_id(request["id"])
        data = definition(kind, request["definition"])
        base = request["base_revision"]
        if base is not None:
            sha(base)
        fingerprint = digest(canonical(request))
        with self.store.locked():
            state, cat = self._state()
            self._owner(state)
            require(cat["space"] is not None, "catalog_not_initialized")
            if op in cat["operations"]:
                event = cat["operations"][op]
                require(event["fingerprint"] == fingerprint, "id_conflict")
                return self._receipt(state, cat, event)
            old = cat["objects"].get((kind, object_id))
            if old:
                self._lookup(state, cat, kind, object_id)
            require(base == (old["revision"] if old else None), "stale_base_revision")
            if kind == "binding":
                require("scope" not in request, "binding_scope_derived")
                assigned_scope = copy.deepcopy(self._entry(state, cat, data["ref"])["scope"])
                if old:
                    require(ref_key(old["definition"]["ref"]) == ref_key(data["ref"]), "binding_identity_immutable")
            else:
                require(old is not None or "scope" in request, "scope_required")
                assigned_scope = scope(request.get("scope", old["scope"] if old else None))
            require(self.service._visible(state, {"scope": assigned_scope}), "unavailable")
            if old:
                require(assigned_scope == old["scope"], "scope_change_requires_maintenance")
            record = {"schema": SCHEMA, "kind": kind, "id": object_id, "stage": "candidate",
                      "definition": data, "scope": assigned_scope, "parent_revision": base}
            self._validate_graph(state, cat, record)
            actor = actor_for(self.service.context.caller, "revise" if old else "submit",
                              request.get("actor_claim"), self.service.actor_identity)
            unchanged = old is not None and data == old["definition"]
            if unchanged:
                result = {"state": "unchanged", "kind": kind, "id": object_id, "revision": old["revision"]}
                record = None
            else:
                require(len(cat["history"]) < MAX_HISTORY and (old is not None or len(cat["objects"]) < MAX_OBJECTS),
                        "catalog_capacity")
                parent = [{"body": "", "meta": old["definition"], "audit": old["audit"]}] if old else []
                record["audit"] = create_audit("", data, parent, actor, self.service.clock())
                record["change_count"] = old["change_count"] + 1 if old else 0
                record["aliases"] = sorted(set((old["aliases"] if old else []) + data.get("aliases", [])))
                if kind in {"category", "view"}:
                    structural = ("parent_id", "includes", "excludes") if kind == "category" else ("selector",)
                    changed = old is None or any(data[k] != old["definition"][k] for k in structural)
                    record["structure_updated_at"] = (record["audit"]["recorded_at"] if changed else
                                                      old["structure_updated_at"])
                record["revision"] = digest(canonical(record))
                result = {"state": "saved", "kind": kind, "id": object_id, "revision": record["revision"]}
            self.store.append({"type": "catalog_change", "schema": SCHEMA, "operation_id": op,
                               "fingerprint": fingerprint, "record": record, "result": result})
            return result

    def get(self, kind, object_id, revision=None):
        with self.store.locked():
            state, cat = self._state()
            row = self._lookup(state, cat, kind, object_id, revision)
            if kind == "binding":
                require(self._dependencies_available(state, cat, row["definition"]["ref"]), "unavailable")
                require(all(self._dependencies_available(state, cat, ref)
                            for ref in row["definition"]["required_refs"]), "unavailable")
            result = copy.deepcopy(row)
            result.update(based_on_revision=cat["generation"], scope_revision=state["policy"]["revision"])
            return result

    def resolve(self, kind, alias):
        require(kind in {"project", "category", "view"} and type(alias) is str and len(alias) <= 500)
        with self.store.locked():
            state, cat = self._state()
            result = [copy.deepcopy(row) for (typ, _), row in sorted(cat["objects"].items())
                      if typ == kind and alias in row["aliases"] and self._visible(state, cat, row)]
            if kind == "category" and cat.get("category_routes"):
                for row in result:
                    row["redirects"] = self._category_redirects(state, cat, row["id"])
            return result

    def _category_redirects(self, state, cat, category_id):
        route = cat.get("category_routes", {}).get(category_id, {})
        redirects = []
        for target in route.get("targets", []):
            row = cat["objects"].get(("category", target))
            if row and self._visible(state, cat, row):
                redirects.append({"id": target, "revision": row["revision"],
                                  "title": row["definition"]["title"]})
        return redirects

    def _leaf_redirects(self, state, cat, selector):
        """Retain explicit old revision entrances without double-counting members."""
        result = []
        for (kind, _), binding in sorted(cat["objects"].items()):
            if kind != "binding":
                continue
            data = binding["definition"]
            if selector["category_id"] is not None and selector["category_id"] != data["category_id"]:
                continue
            if selector["project_id"] is not None and selector["project_id"] not in data["project_ids"]:
                continue
            if selector["task_type"] is not None and selector["task_type"] not in (data["applicability"]["task_types"] or []):
                continue
            ref = data["ref"]
            route = state["routes"].get(ref["id"])
            if not route or route["source_revision"] != ref["revision"] or not self._visible(state, cat, binding):
                continue
            targets = []
            try:
                source = self._entry(state, cat, ref)
                if selector["kind"] is not None and selector["kind"] != source["meta"]["kind"]:
                    continue
                if not self._dependencies_available(state, cat, ref):
                    continue
                for raw in route["targets"]:
                    target_ref = {"knowledge_space": cat["space"], **raw}
                    target = self._entry(state, cat, target_ref)
                    target_binding = self._binding(cat, target_ref)
                    require((target_binding is None or self._visible(state, cat, target_binding)) and
                            self._dependencies_available(state, cat, target_ref), "unavailable")
                    targets.append({"ref": target_ref, "title": target["meta"]["title"]})
            except KBError as error:
                if error.code != "unavailable":
                    raise
                continue
            result.append({"source": copy.deepcopy(ref), "title": source["meta"]["title"], "targets": targets})
        return result

    def resolve_project(self, node_id, local_alias):
        logical_name(node_id)
        logical_name(local_alias)
        with self.store.locked():
            state, cat = self._state()
            for (kind, _), row in cat["objects"].items():
                data = row["definition"]
                if (kind == "mapping" and data["node_id"] == node_id and data["local_alias"] == local_alias
                        and self._visible(state, cat, row)):
                    return {"state": "mapped", "project_id": data["project_id"]}
            return {"state": "unresolved"}

    def _members(self, state, cat, selector):
        members = {}
        for (kind, _), binding in cat["objects"].items():
            if kind != "binding" or not self._visible(state, cat, binding):
                continue
            data = binding["definition"]
            ref = data["ref"]
            from agent_knowledge.structure.projection import routed_revision
            if routed_revision(state, ref["id"], ref["revision"]):
                continue
            try:
                entry = self._entry(state, cat, ref)
            except KBError as error:
                if error.code != "unavailable":
                    raise
                continue
            if selector["category_id"] is not None and selector["category_id"] != data["category_id"]:
                continue
            if selector["project_id"] is not None and selector["project_id"] not in data["project_ids"]:
                continue
            if selector["kind"] is not None and selector["kind"] != entry["meta"]["kind"]:
                continue
            if selector["task_type"] is not None and selector["task_type"] not in (data["applicability"]["task_types"] or []):
                continue
            available = self._dependencies_available(state, cat, ref)
            members[ref_key(ref)] = {"ref": copy.deepcopy(ref), "title": entry["meta"]["title"],
                "kind": entry["meta"]["kind"], "availability": "reference_only" if available else "unavailable",
                "actionable": False}
        return [members[key] for key in sorted(members)]

    def preview(self, view_id):
        with self.store.locked():
            state, cat = self._state()
            view = self._lookup(state, cat, "view", view_id)
            members = self._members(state, cat, view["definition"]["selector"])
            entities = {(m["ref"]["knowledge_space"], m["ref"]["id"]) for m in members}
            return {"stage": "candidate", "view_id": view_id, "revision": view["revision"],
                    "based_on_revision": cat["generation"], "members": members,
                    "leaf_redirects": self._leaf_redirects(state, cat, view["definition"]["selector"]),
                    "entity_count": len(entities), "revision_count": len(members),
                    "scope_revision": state["policy"]["revision"], "control_checkpoint": state["control_checkpoint"],
                    "coverage": "registered-candidate-bindings", "usage_events_written": 0}

    def browse(self, category_id):
        """Generate a direct-child directory from one locked authorized snapshot."""
        with self.store.locked():
            state, cat = self._state()
            category = self._lookup(state, cat, "category", category_id)
            children = [{"id": row["id"], "revision": row["revision"], "title": row["definition"]["title"]}
                        for (kind, _), row in sorted(cat["objects"].items())
                        if kind == "category" and row["definition"]["parent_id"] == category_id
                        and self._visible(state, cat, row)]
            members = self._members(state, cat, {"category_id": category_id, "project_id": None,
                                                 "kind": None, "task_type": None})
            redirects = self._category_redirects(state, cat, category_id)
            return {"stage": "candidate", "category": copy.deepcopy(category), "children": children,
                    "redirects": redirects,
                    "leaf_redirects": self._leaf_redirects(state, cat, {"category_id": category_id,
                        "project_id": None, "kind": None, "task_type": None}),
                    "members": members, "child_count": len(children), "revision_count": len(members),
                    "entity_count": len({(m["ref"]["knowledge_space"], m["ref"]["id"]) for m in members}),
                    "based_on_revision": cat["generation"], "scope_revision": state["policy"]["revision"],
                    "control_checkpoint": state["control_checkpoint"], "usage_events_written": 0}

    def assess(self, ref, environment, purpose="reference"):
        environment = plain(environment)
        with self.store.locked():
            state, cat = self._state()
            entry = copy.deepcopy(self._entry(state, cat, ref))
            require(self._dependencies_available(state, cat, ref), "unavailable")
            require(not entry["meta"].get("required_extensions"), "unsupported_extension_use")
            original_conditions_missing = not entry["meta"].get("preconditions")
            binding = self._binding(cat, ref)
            if binding:
                app = binding["definition"]["applicability"]
                conditions = entry["meta"].setdefault("preconditions", [])
                for key, field in (("project_ids", "project_id"), ("task_types", "task_type")):
                    if app[key] is not None:
                        conditions.append({"field": field, "op": "in", "value": app[key]})
            result = assess(entry, environment, purpose, self.service._overlay(state, entry))
            if original_conditions_missing and not any(item["reason"] == "missing_conditions" for item in result["missing"]):
                result["missing"].append({"field": "preconditions", "reason": "missing_conditions", "required": True})
                if not result["violated"]:
                    result["state"] = "unknown"
            result.update(knowledge_space=cat["space"], catalog_revision=cat["generation"],
                          scope_revision=state["policy"]["revision"], stage="candidate", actionable=False,
                          allowed_uses=["reference"])
            validate_response(result)
            return result

    def status(self, operation_id):
        request_id(operation_id)
        with self.store.locked():
            state, cat = self._state()
            self._owner(state)
            event = cat["operations"].get(operation_id)
            return self._receipt(state, cat, event) if event else {"state": "not_acknowledged"}
