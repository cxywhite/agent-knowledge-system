"""Bounded review packets and read-only publication views for trusted local callers.

The controller owns review and activation. This module never appends a Store
event. Immutable source bytes are pinned; today's policy, entity boundaries and
required-dependency restrictions remain authoritative. This is not a process
isolation boundary: callers sharing the Store are trusted installation code.
"""
from __future__ import annotations

import copy
import math
from types import SimpleNamespace

from agent_knowledge.search.assess import assess, validate_response
from agent_knowledge.catalog.service import Catalog
from agent_knowledge.catalog.contract import (MAX_DEPENDENCIES, definition, object_links,
                               plain, reference, ref_key)
from agent_knowledge.records.model import CONTRACT_VERSION, logical_name, revision_for
from agent_knowledge.catalog.review_contract import SCHEMA, CRITERIA, current_policy, policy_digest
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.search.index import build_segment
from agent_knowledge.records.service import Context, Service
from agent_knowledge.usage.contract import identifier, require, sha
from agent_knowledge.structure.projection import maintenance_from_event, routed_revision


def baseline(state, cat, active_revision):
    return {"source_generation": state["snapshot"]["generation"],
            "catalog_revision": cat["generation"],
            "content_generation": state["content_generation"],
            "index_generation": state["index_generation"],
            "scope_revision": state["policy"]["revision"],
            "control_checkpoint": state["control_checkpoint"],
            "active_publication": active_revision}


def _bounded(value, maximum):
    """Validate exact JSON types, cycles, depth and bytes before deepcopy."""
    remaining, active = maximum, set()

    def visit(item, depth=0):
        nonlocal remaining
        require(depth <= 32 and remaining >= 0, "publication_packet_limit")
        kind = type(item)
        require(kind in (dict, list, str, int, float, bool, type(None)),
                "invalid_publication_packet")
        if kind in (dict, list):
            require(id(item) not in active, "invalid_publication_packet")
            require(len(item) <= maximum, "publication_packet_limit")
            active.add(id(item))
            remaining -= 2 + max(0, len(item) - 1) + (len(item) if kind is dict else 0)
            if kind is dict:
                for key, child in item.items():
                    require(type(key) is str, "invalid_publication_packet")
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
            active.remove(id(item))
        else:
            if kind is float:
                require(math.isfinite(item), "invalid_publication_packet")
            if kind is str:
                require(len(item) <= maximum, "publication_packet_limit")
            if kind is int:
                require(item.bit_length() <= 128, "invalid_publication_packet")
            try:
                remaining -= len(canonical(item))
            except (ValueError, UnicodeError):
                raise KBError("invalid_publication_packet") from None
        require(remaining >= 0, "publication_packet_limit")

    visit(value)
    require(len(canonical(value)) <= maximum, "publication_packet_limit")


def _catalog_at(service, state):
    # Reuse the Catalog parser without rereading the live Store or taking a lock.
    reader = SimpleNamespace(store=service.store, _state=lambda: state,
                             _profile=service._profile)
    return Catalog(reader)._state()[1]


def _selected_state(state, entries):
    """Detach the selected entry/head/alias maps without changing source state."""
    selected = dict(state, entries=entries)
    selected["heads"] = {eid: {rev for rev in heads if (eid, rev) in entries}
                         for eid, heads in state["heads"].items()
                         if any((eid, rev) in entries for rev in heads)}
    # Unselected historical aliases never become publication discovery names.
    selected["aliases"] = {}
    for entry in entries.values():
        for alias in entry["meta"].get("aliases", []):
            selected["aliases"].setdefault(alias, set()).add(entry["id"])
    return selected


def _search_heads(state):
    return {(eid, rev) for eid, heads in state["heads"].items() for rev in heads
            if not routed_revision(state, eid, rev)}


class _SearchView(Service):
    """Reuse Service.search on one frozen view, including exact ID/alias ranking.

    Text discovery already selects heads in Service.search. Apply that same
    boundary to exact redirect endpoints, which may otherwise be historical.
    The packet supplies a memory segment; published reads use source segments.
    """
    def __init__(self, service, state, segment=None):
        super().__init__(service.store, service.context, clock=service.clock,
                         extension_registry=service.extension_registry)
        self._source, self._frozen, self._memory_segment = service, dict(state), segment
        if segment is not None:
            self._frozen["segments"] = [{"ref": None}]

    def _state(self, snapshot=None):
        require(snapshot is None, "unavailable")
        return self._frozen

    def _profile(self, state, permission=None):
        return self._source._profile(state, permission)

    def _visible(self, state, entry):
        return self._source._visible(state, entry)

    def _segment(self, ref):
        return self._memory_segment if self._memory_segment is not None else self._source._segment(ref)

    def _resolve_refs(self, state, entry_id):
        refs, redirected = super()._resolve_refs(state, entry_id)
        return (refs if state.get("reviewed_routes") else refs & _search_heads(state)), redirected


def _project(state, cat, projects, max_objects=2048, max_entries=1024, *, include_routes=False, extra_refs=()):
    """All scoped candidates, all scoped heads, and exact dependency closure.

    Nothing is filtered by a reader here: an invisible selected object is an
    error for packet construction, and a denied object for published reading.
    """
    require(cat["space"] is not None, "catalog_not_initialized")
    objects = {key: row for key, row in cat["objects"].items()
               if row["scope"]["project"] in projects}
    require(len(objects) <= max_objects, "publication_object_limit")
    projected = dict(cat, objects=objects,
                     history={(*key, row["revision"]): row for key, row in objects.items()},
                     operations={})
    if include_routes:
        projected["history"] = {key: row for key, row in cat["history"].items() if key[:2] in objects}
    for row in objects.values():
        require(all(target in objects for target in object_links(row["kind"], row["definition"])),
                "publication_scope_incomplete")
    Catalog._validate_dependency_budget(objects)
    roots = {(eid, rev) for eid, heads in state["heads"].items() for rev in heads
             if state["entries"][(eid, rev)]["scope"]["project"] in projects}
    bindings = {ref_key(row["definition"]["ref"]): row for (kind, _), row in objects.items()
                if kind == "binding"}
    for key in bindings:
        require(key[0] == cat["space"], "publication_scope_incomplete")
        roots.add(key[1:])
    for ref in extra_refs:
        ref = reference(ref)
        require(ref["knowledge_space"] == cat["space"], "publication_scope_incomplete")
        roots.add((ref["id"], ref["revision"]))
    if include_routes:
        for row in projected["history"].values():
            if row["kind"] == "binding":
                for ref in [row["definition"]["ref"], *row["definition"]["required_refs"]]:
                    require(ref["knowledge_space"] == cat["space"], "publication_scope_incomplete")
                    roots.add((ref["id"], ref["revision"]))
        # Retained structural evidence is part of a complete inherited review.
        for row in state["snapshot"]["events"]:
            event = row["event"]
            if event.get("maintenance") is not None and set(event["scope_projects"]) & set(projects):
                evidence = event["maintenance"]["change"]["evidence"]
                for ref in evidence["source_refs"] + evidence["counterexamples"]:
                    key = ref["id"], ref["revision"]
                    require(ref["knowledge_space"] == cat["space"] and key in state["entries"],
                            "publication_scope_incomplete")
                    if state["entries"][key]["scope"]["project"] in projects:
                        roots.add(key)
        for eid, route in state["routes"].items():
            source = (eid, route["source_revision"])
            if state["entries"][source]["scope"]["project"] in projects:
                roots.add(source)
    selected = {}
    for root in sorted(roots):
        pending, seen = [root], set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            require(len(seen) <= MAX_DEPENDENCIES, "dependency_limit")
            entry = state["entries"].get(key)
            require(entry is not None and entry["scope"]["project"] in projects,
                    "publication_scope_incomplete")
            heads = state["heads"].get(key[0], ())
            require(bool(heads) and all(state["entries"][(key[0], rev)]["scope"]["project"]
                                        in projects for rev in heads), "publication_scope_incomplete")
            selected[key] = entry
            require(len(selected) <= max_entries, "publication_entry_limit")
            binding = bindings.get((cat["space"], *key))
            if binding:
                for ref in binding["definition"]["required_refs"]:
                    ref = reference(ref)
                    require(ref["knowledge_space"] == cat["space"], "publication_scope_incomplete")
                    pending.append((ref["id"], ref["revision"]))
            if include_routes and routed_revision(state, *key):
                pending.extend((r["id"], r["revision"]) for r in state["routes"][key[0]]["targets"])
    projected["category_routes"] = {eid: copy.deepcopy(route)
        for eid, route in cat.get("category_routes", {}).items() if ("category", eid) in objects}
    for route in projected["category_routes"].values():
        require(all(("category", eid) in objects for eid in route["targets"]), "publication_scope_incomplete")
    return projected, selected


def build_packet(catalog, state, cat, policy, active_revision, reason, questions, *, include_routes=False, extra_refs=()):
    """Called under the controller's Store lock; never acquires another lock."""
    policy = current_policy(catalog.service, lambda: policy, state)
    require(not state["snapshot"]["incomplete"], "current_state_unavailable")
    require(state["index_generation"] is not None and
            state["index_content_generation"] == state["content_generation"], "index_incomplete")
    require(type(reason) is str and len(reason) <= 4000 and bool(reason.strip()), "invalid_publication_reason")
    if active_revision is not None:
        sha(active_revision)
    require(type(questions) is list and 1 <= len(questions) <= 16, "invalid_publication_questions")
    _bounded(questions, policy.max_packet_bytes)
    checks = []
    for question in questions:
        require(type(question) is dict and set(question) == {"query", "expected_refs"},
                "invalid_publication_questions")
        query, refs = question["query"], question["expected_refs"]
        require(type(query) is str and 0 < len(query.strip()) <= 2000 and
                type(refs) is list and 1 <= len(refs) <= 256, "invalid_publication_questions")
        checked = [reference(ref) for ref in refs]
        require(len({ref_key(ref) for ref in checked}) == len(checked), "invalid_publication_questions")
        checks.append({"query": query, "expected_refs": checked})
    projected, entries = _project(state, cat, policy.projects, policy.max_objects, policy.max_entries,
                                  include_routes=include_routes, extra_refs=extra_refs)
    require(include_routes or not any(row["event"].get("maintenance") is not None and
            set(row["event"].get("scope_projects", [])) & set(policy.projects)
            for row in state["snapshot"]["events"]), "publication_structure_not_supported")
    require(include_routes or not (set(state["routes"]) & {eid for eid, _ in entries}),
            "publication_routes_not_supported")
    reviewer_service = Service(catalog.store, Context(policy.reviewer, catalog.service.context.model),
                               clock=catalog.service.clock,
                               extension_registry=catalog.service.extension_registry)
    reviewer = Catalog(reviewer_service)
    reviewer_service._profile(state, "review")
    for row in projected["objects"].values():
        _bounded(row, policy.max_packet_bytes)
        require(row["revision"] == digest(canonical({k: v for k, v in row.items() if k != "revision"})),
                "catalog_integrity")
        definition(row["kind"], row["definition"])
        for reader in (catalog, reviewer):
            require(reader._visible(state, projected, row), "unavailable")
            reader._validate_graph(state, projected, row)
    if include_routes:
        for row in projected["history"].values():
            for reader in (catalog, reviewer):
                require(reader._visible(state, projected, row), "unavailable")
    for key, entry in entries.items():
        _bounded(entry, policy.max_packet_bytes)
        require(revision_for(entry) == entry["revision"], "integrity_error")
        ref = {"knowledge_space": cat["space"], "id": key[0], "revision": key[1]}
        for reader in (catalog, reviewer):
            reader._entry(state, projected, ref)
        # Exact records cannot be redacted. Reject hidden metadata endpoints.
        for field in ("related_ids", "replacement_ids"):
            for eid in entry["meta"].get(field, []):
                heads = state["heads"].get(eid, ())
                require(bool(heads) and all((eid, rev) in entries for rev in heads),
                        "publication_scope_incomplete")
    search_state = _selected_state(state, entries)
    search_state["reviewed_routes"] = include_routes
    search_state.update(publication={"scope_projects": list(policy.projects)},
                        publication_catalog=projected, current_catalog=cat,
                        current_state=state, control_heads=state["heads"])
    search_service = PublishedService(catalog.service)
    segment = build_segment([entries[key] for key in sorted(entries)])
    search_view = _SearchView(search_service, search_state, segment)
    searchable = _search_heads(search_state)
    results = []
    for question in checks:
        expected = {ref_key(ref) for ref in question["expected_refs"]}
        require(all(space == cat["space"] and (eid, rev) in entries for space, eid, rev in expected),
                "query_target_outside_packet")
        require(include_routes or all((eid, rev) in searchable for _, eid, rev in expected), "query_target_not_searchable")
        # Service.search is the shared implementation for ranking, exact names,
        # redirects, authorization and enrichment. Generation is represented in
        # baseline only: review-log appends must not change the packet's hits.
        hits = [{k: v for k, v in hit.items() if k != "generation"}
                for hit in search_view.search(question["query"], limit=50)["matches"]]
        matched = {(cat["space"], hit["id"], hit["revision"]) for hit in hits
                   if hit["match_status"] == "found"}
        require(expected <= matched, "query_targets_not_matched")
        results.append({"query": question["query"], "limit": 50, "matches": hits,
                        "all_expected_matched": True})
    controls = [{"ref": {"knowledge_space": cat["space"], "id": key[0], "revision": key[1]},
                 "control": catalog.service._overlay(state, entries[key])} for key in sorted(entries)]
    packet = {"schema": SCHEMA, "knowledge_space": cat["space"],
              "baseline": baseline(state, cat, active_revision), "policy_digest": policy_digest(policy),
              "criteria": CRITERIA, "scope_projects": list(policy.projects),
              "recipient_id": policy.recipient_id, "purpose": policy.purpose,
              "reason": reason, "questions": checks,
              "objects": [projected["objects"][key] for key in sorted(projected["objects"])],
              "knowledge": [entries[key] for key in sorted(entries)], "controls": controls,
              "query_results": results}
    if include_routes:
        packet["object_history"] = [projected["history"][key] for key in sorted(projected["history"])]
        packet["routes"] = {eid: copy.deepcopy(route) for eid, route in state["routes"].items()
                             if (eid, route["source_revision"]) in entries}
        packet["category_routes"] = projected["category_routes"]
    _bounded(packet, policy.max_packet_bytes)
    return copy.deepcopy(packet)


def _activation(event):
    required = {"type", "schema", "operation_id", "proposal_id", "review_id", "packet_digest",
                "source_generation", "scope_projects", "publication_revision"}
    require(type(event) is dict and required <= event.keys() and
            not set(event) - required - {"fingerprint", "_objects", "maintenance"}, "publication_integrity")
    require(event["type"] == "publication_activate" and event["schema"] == SCHEMA,
            "publication_integrity")
    for field in ("operation_id", "proposal_id", "review_id"):
        identifier(event[field])
    for field in ("packet_digest", "source_generation", "publication_revision"):
        sha(event[field])
    if "fingerprint" in event:
        sha(event["fingerprint"])
    projects = event["scope_projects"]
    require(type(projects) is list and 1 <= len(projects) <= 64 and
            all(type(p) is str for p in projects) and len(set(projects)) == len(projects),
            "publication_integrity")
    for project in projects:
        logical_name(project)
    payload = {k: v for k, v in event.items() if k not in {"publication_revision", "_objects"}}
    require(event["publication_revision"] == digest(canonical(payload)), "publication_integrity")
    maintenance_from_event(event)
    return copy.deepcopy(event)


class PublishedService(Service):
    def __init__(self, service, publication_revision=None):
        require(isinstance(service, Service), "store_binding")
        if publication_revision is not None:
            sha(publication_revision)
        super().__init__(service.store, service.context, clock=service.clock,
                         actor_identity=service.actor_identity,
                         extension_registry=service.extension_registry)
        self.publication_revision = publication_revision

    def _profile(self, state, permission=None):
        require(permission is None, "publication_read_only")
        profile = copy.deepcopy(super()._profile(state))
        if "publication" in state:
            profile["projects"] = [p for p in profile["projects"]
                                   if p in state["publication"]["scope_projects"]]
        return profile

    def _state(self, snapshot=None):
        # Catalog/Worksets already hold this lock. Never nest Store.locked().
        if not self.store._held:
            with self.store.locked():
                return self._state(snapshot)
        current_snapshot = self.store.snapshot()
        require(not current_snapshot["incomplete"], "current_state_unavailable")
        self.store._verify_dependencies(full=True)
        chosen = None
        for row in current_snapshot["events"]:
            if row["event"]["type"] != "publication_activate":
                continue
            try:
                event = _activation(row["event"])
            except KBError:
                raise KBError("publication_integrity") from None
            if self.publication_revision is None or event["publication_revision"] == self.publication_revision:
                chosen = (row, event)
        require(chosen is not None, "publication_missing")
        activation_row, publication = chosen
        events = current_snapshot["events"]
        for row in events:
            conflict = row["event"]
            if (row["sequence"] <= activation_row["sequence"] or
                    conflict["type"] != "publication_conflict" or
                    conflict.get("call_id") != publication["review_id"]):
                continue
            fields = {"schema", "type", "operation_id", "call_id",
                      "previous_receipt_digest", "incoming_receipt_digest"}
            require(set(conflict) - {"_objects"} == fields and conflict["schema"] == SCHEMA,
                    "publication_integrity")
            try:
                identifier(conflict["operation_id"])
                identifier(conflict["call_id"])
                sha(conflict["previous_receipt_digest"])
                sha(conflict["incoming_receipt_digest"])
            except KBError:
                raise KBError("publication_integrity") from None
            raise KBError("publication_review_conflict")
        position = next((i for i, row in enumerate(events)
                         if row["commit"] == publication["source_generation"]), None)
        require(position is not None and events[position]["sequence"] < activation_row["sequence"],
                "publication_integrity")
        if "maintenance" in publication:
            position = next(i for i, row in enumerate(events) if row["commit"] == activation_row["commit"])
        source_snapshot = {"events": events[:position + 1], "generation": events[position]["commit"],
                           "sequence": events[position]["sequence"], "incomplete": []}
        if snapshot is not None:
            require(snapshot == source_snapshot, "unavailable")
        current = Service._state(self, current_snapshot)
        state = Service._state(self, source_snapshot)
        require(state["index_generation"] is not None and
                state["index_content_generation"] == state["content_generation"], "publication_integrity")
        # Parse with ordinary Service permissions before applying read-only API restrictions.
        raw_service = Service(self.store, self.context, clock=self.clock,
                              extension_registry=self.extension_registry)
        state["policy"] = current["policy"]
        source_cat = _catalog_at(raw_service, state)
        current_cat = _catalog_at(raw_service, current)
        reviewed_routes = "maintenance" in publication
        projected, entries = _project(state, source_cat, publication["scope_projects"], include_routes=reviewed_routes)
        _bounded({"objects": list(projected["objects"].values()), "knowledge": list(entries.values()),
                  "object_history": list(projected["history"].values()) if reviewed_routes else []},
                 1048576)
        state = _selected_state(state, entries)
        state["requests"], state["feedback"] = {}, []
        state["policy"], state["control"] = current["policy"], current["control"]
        state["control_checkpoint"] = current["control_checkpoint"]
        state["control_heads"], state["current_state"] = current["heads"], current
        state["publication"] = publication
        state["reviewed_routes"] = reviewed_routes
        projected["generation"] = publication["publication_revision"]
        state["publication_catalog"], state["current_catalog"] = projected, current_cat
        self._profile(state)
        return state

    def _scope_visible(self, state, entry):
        if (entry["scope"]["project"] not in state["publication"]["scope_projects"] or
                not Service._visible(self, state, entry)):
            return False
        if "kind" not in entry:  # Knowledge entities also obey every current head's boundary.
            current = state["current_state"]
            heads = current["heads"].get(entry["id"], ())
            return bool(heads) and all(
                current["entries"][(entry["id"], rev)]["scope"]["project"]
                in state["publication"]["scope_projects"] and
                Service._visible(self, state, current["entries"][(entry["id"], rev)]) for rev in heads)
        return True

    def _boundary_catalog(self, state):
        reader = SimpleNamespace(store=self.store,
                                 _visible=lambda unused, row: self._scope_visible(state, row))
        return Catalog(reader)

    def _object_visible(self, state, record):
        reader = self._boundary_catalog(state)
        source, current = state["publication_catalog"], state["current_catalog"]
        key = record["kind"], record["id"]
        if source["history"].get((*key, record["revision"])) != record:
            return False
        now = current["objects"].get(key)
        return (now is not None and reader._visible(state, source, record) and
                reader._visible(state["current_state"], current, now))

    def _knowledge_visible(self, state, entry):
        source, current = state["publication_catalog"], state["current_catalog"]
        boundary = self._boundary_catalog(state)
        pending, seen = [(entry["id"], entry["revision"])], set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > MAX_DEPENDENCIES:
                return False
            item = state["entries"].get(key)
            if item is None or not self._scope_visible(state, item):
                return False
            ref = {"knowledge_space": source["space"], "id": key[0], "revision": key[1]}
            frozen = boundary._binding(source, ref)
            required = frozen["definition"]["required_refs"] if frozen else []
            if frozen and not self._object_visible(state, frozen):
                return False
            # An unreviewed new dependency must deny the old leaf, never inject
            # its body. Check bindings of the exact revision and today's heads.
            revisions = {key[1], *state["current_state"]["heads"].get(key[0], ())}
            for (kind, _), binding in current["objects"].items():
                if kind != "binding":
                    continue
                bound = binding["definition"]["ref"]
                if bound["id"] != key[0] or bound["revision"] not in revisions:
                    continue
                if ({ref_key(r) for r in binding["definition"]["required_refs"]} !=
                        {ref_key(r) for r in required} or
                        binding["definition"]["applicability"] !=
                        (frozen["definition"]["applicability"] if frozen else
                         {"project_ids": None, "task_types": None}) or
                        not boundary._visible(state["current_state"], current, binding)):
                    return False
            pending.extend((ref["id"], ref["revision"]) for ref in required)
        return True

    def _visible(self, state, entry):
        if "publication" not in state:
            # Internal current route checks must still use the published view;
            # _public_entry below supplies that view explicitly.
            return False
        if "kind" in entry:
            return self._object_visible(state, entry) and (entry["kind"] != "binding" or
                self._knowledge_visible(state, entry["definition"]["ref"]))
        return self._knowledge_visible(state, entry)

    def _public_entry(self, state, entry):
        result = super()._public_entry(state, entry)
        # Keep current routing control, but only expose already published targets.
        route = state["current_state"]["routes"].get(entry["id"])
        if route and route["source_revision"] == entry["revision"]:
            result["routing"] = {"kind": route["kind"], "reason": route["reason"], "targets": [dict(ref)
                for ref in route["targets"] if (ref["id"], ref["revision"]) in state["entries"] and
                self._visible(state, state["entries"][(ref["id"], ref["revision"])])]}
        return result

    def read(self, entry_id, revision=None, generation=None):
        state = self._state()
        require(generation is None or generation in
                {state["snapshot"]["generation"], state["publication"]["publication_revision"]}, "unavailable")
        if revision:
            ids = {entry_id} if entry_id in state["heads"] else state["aliases"].get(entry_id, {entry_id})
            refs, redirected = {(eid, revision) for eid in ids}, False
        else:
            refs, redirected = self._resolve_refs(state, entry_id)
        entries = [self._public_entry(state, state["entries"][key]) for key in sorted(refs)
                   if key in state["entries"] and self._visible(state, state["entries"][key])]
        require(bool(entries), "unavailable")
        return {"entries": entries, "generation": state["snapshot"]["generation"],
                "publication_revision": state["publication"]["publication_revision"],
                "redirected": redirected, "control_checkpoint": state["control_checkpoint"]}

    def search(self, query, limit=5, project=None, only_project=False):
        state = self._state()
        return _SearchView(self, state).search(query, limit, project, only_project)

    def assess(self, entry_id, revision, environment, purpose="reference"):
        if not self.store._held:
            with self.store.locked():
                return self.assess(entry_id, revision, environment, purpose)
        state = self._state()
        cat = state["publication_catalog"]
        ids = {entry_id} if entry_id in state["heads"] else state["aliases"].get(entry_id, {entry_id})
        entries = [state["entries"][(eid, revision)] for eid in sorted(ids)
                   if (eid, revision) in state["entries"] and
                   self._visible(state, state["entries"][(eid, revision)])]
        require(bool(entries), "unavailable")
        ref = {"knowledge_space": cat["space"], "id": entries[0]["id"], "revision": revision}
        return PublishedCatalog(self)._assess_snapshot(state, cat, ref, environment, purpose)

    def status(self, change_id=None, candidate_revision="1", operation="submit", space="personal"):
        state = self._state()
        if change_id:
            return {"state": "not_acknowledged"}
        visible = {(eid, rev) for eid, heads in state["heads"].items() for rev in heads
                   if self._visible(state, state["entries"][(eid, rev)])}
        return {"contract_version": CONTRACT_VERSION, "mode": "local", "network_enabled": False,
                "entries_visible": len(visible),
                "entries_current": sum(not routed_revision(state, eid, rev) for eid, rev in visible),
                "generation": state["snapshot"]["generation"],
                "publication_revision": state["publication"]["publication_revision"],
                "control_checkpoint": state["control_checkpoint"],
                "searchable_generation": state["index_generation"], "shared_receipt": None,
                "backup_ack": None, "storage": None, "incomplete_artifacts": 0}


class PublishedCatalog(Catalog):
    def __init__(self, service):
        super().__init__(service if isinstance(service, PublishedService) else PublishedService(service))

    def _owner(self, state):
        raise KBError("publication_read_only")

    def _state(self):
        state = self.service._state()
        return state, state["publication_catalog"]

    def _entry(self, state, cat, ref):
        entry = super()._entry(state, cat, ref)
        require(self.service._knowledge_visible(state, entry), "unavailable")
        return entry

    def _visible(self, state, cat, record, trail=()):
        return self.service._visible(state, record) and super()._visible(state, cat, record, trail)

    @staticmethod
    def capabilities():
        return dict(Catalog.capabilities(), stage="published", writes="refused",
                    worksets=True, trusted_review_publication=True)

    def preview(self, view_id):
        return dict(super().preview(view_id), stage="published", coverage="reviewed-publication-bindings")

    def browse(self, category_id):
        return dict(super().browse(category_id), stage="published")

    def assess(self, ref, environment, purpose="reference"):
        if not self.store._held:
            with self.store.locked():
                return self.assess(ref, environment, purpose)
        state, cat = self._state()
        return self._assess_snapshot(state, cat, ref, environment, purpose)

    def _assess_snapshot(self, state, cat, ref, environment, purpose):
        """Both assessment APIs use one locked state and Catalog reference semantics."""
        environment, root = plain(environment), reference(ref)
        root_key = ref_key(root)
        pending, seen = [root], set()
        while pending:
            child = pending.pop()
            key = ref_key(child)
            if key in seen:
                continue
            require(len(seen) < MAX_DEPENDENCIES, "dependency_limit")
            seen.add(key)
            entry = self._entry(state, cat, child)
            if key != root_key:
                control = self.service._overlay(state, entry)
                require(control.get("lifecycle") == "active" and control.get("disputes") == [],
                        "dependency_control_blocked")
                result = self._assess_entry_snapshot(state, cat, child, environment, purpose)
                require(result["state"] == "applicable", "dependency_assessment_blocked")
            binding = self._binding(cat, child)
            if binding:
                pending.extend(binding["definition"]["required_refs"])
        return self._assess_entry_snapshot(state, cat, root, environment, purpose)

    def _assess_entry_snapshot(self, state, cat, root, environment, purpose):
        """Evaluate one exact entry with its frozen binding and current control."""
        entry = copy.deepcopy(self._entry(state, cat, root))
        self.service.extension_registry.validate(entry["meta"].get("extensions", {}),
                                                required=entry["meta"].get("required_extensions", []))
        require(not entry["meta"].get("required_extensions"), "unsupported_extension_use")
        original_conditions_missing = not entry["meta"].get("preconditions")
        binding = self._binding(cat, root)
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
                      generation=state["snapshot"]["generation"],
                      scope_revision=state["policy"]["revision"], stage="published", actionable=False,
                      allowed_uses=["reference"])
        validate_response(result)
        return result
