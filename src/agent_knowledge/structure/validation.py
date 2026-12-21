"""Pure stage-4 structural checks over caller-supplied, current projections.

The controller supplies a trusted ReviewPolicy and owns locking, replay, review,
and activation. Nothing here reads a Store, changes a projection, or grants an
approval. Failures are KBError codes without hidden identifiers or counts.
Graph limits apply to every root, including historical ancestors. Reports only
contain references that have passed the current scope and dependency boundary.
"""
from __future__ import annotations

import copy

from agent_knowledge.catalog.contract import (definition, object_links, reference,
                               ref_key, require, sha)
from agent_knowledge.records.model import logical_name, text, valid_id
from agent_knowledge.catalog.review_contract import ReviewPolicy
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.structure.contract import clean_change


_KINDS = {"bootstrap", "relocate", "category_split", "category_merge",
          "leaf_split", "leaf_merge", "deduplicate", "restore", "generalize"}
_LEAF_KINDS = {"leaf_split", "leaf_merge", "deduplicate", "generalize"}
_META_CONDITIONS = ("preconditions", "platforms", "excluded_conditions",
                    "component_versions", "project_ids", "required_extensions",
                    "extensions")
_LEVEL = {"proposed": 0, "observed": 1, "source_backed": 1, "reproduced": 2}
_MAX_DEPTH, _MAX_NODES = 64, 256


def _ref(space, key):
    return {"knowledge_space": space, "id": key[0], "revision": key[1]}


def _refs(values):
    require(type(values) is list and len(values) <= _MAX_NODES, "invalid_structure_refs")
    result = [reference(value) for value in values]
    require(len({ref_key(value) for value in result}) == len(result), "invalid_structure_refs")
    return result


def _items(values):
    require(type(values) is list, "invalid_structure_conditions")
    return {canonical(value) for value in values}


def _subset(original, replacement, code):
    require(_items(original) <= _items(replacement), code)


def _restricted(original, replacement):
    """None/empty means unconstrained; a finite allowed set may only shrink."""
    if original:
        require(bool(replacement) and _items(replacement) <= _items(original),
                "structure_conditions_widened")


def _bounded_graph(graph, code):
    """Check longest path and reachable cardinality, not just first DFS depth."""
    for root in graph:
        reached, active, height = set(), set(), {}

        def visit(node, depth):
            require(depth <= _MAX_DEPTH and node not in active, code)
            reached.add(node)
            require(len(reached) <= _MAX_NODES, code)
            if node in height:
                require(depth + height[node] <= _MAX_DEPTH, code)
                return height[node]
            active.add(node)
            longest = 0
            for child in graph.get(node, ()):
                longest = max(longest, 1 + visit(child, depth + 1))
            active.remove(node)
            height[node] = longest
            return longest

        visit(root, 0)


def _change(raw):
    value = clean_change(raw)
    require(type(value) is dict and set(value) == {
        "kind", "edits", "category_routes", "leaf_routes", "restore_from", "evidence"},
        "invalid_structure_change")
    require(type(value["kind"]) is str and value["kind"] in _KINDS,
            "invalid_structure_kind")
    require(type(value["edits"]) is list and len(value["edits"]) <= 128,
            "structure_edit_limit")
    evidence = value["evidence"]
    require(type(evidence) is dict and set(evidence) == {"case", "source_refs", "counterexamples"},
            "invalid_structure_evidence")
    text(evidence["case"], 4000, True)
    evidence["source_refs"] = _refs(evidence["source_refs"])
    evidence["counterexamples"] = _refs(evidence["counterexamples"])
    for name in ("category_routes", "leaf_routes"):
        routes = value[name]
        require(type(routes) is list and len(routes) <= 128, "invalid_structure_routes")
        seen = set()
        for route in routes:
            require(type(route) is dict and set(route) == {"source", "targets"},
                    "invalid_structure_routes")
            if name == "category_routes":
                source = valid_id(route["source"])
                require(type(route["targets"]) is list and len(route["targets"]) <= _MAX_NODES,
                        "invalid_structure_routes")
                targets = [valid_id(item) for item in route["targets"]]
                require(len(targets) == len(set(targets)), "invalid_structure_routes")
            else:
                source = ref_key(route["source"])
                targets = [ref_key(item) for item in _refs(route["targets"])]
            require(source not in seen and source not in targets, "invalid_structure_routes")
            seen.add(source)
            require(bool(targets) or (name == "category_routes" and value["kind"] == "restore"),
                    "invalid_structure_routes")
    kind = value["kind"]
    require(not value["leaf_routes"] or kind in _LEAF_KINDS, "unexpected_leaf_routes")
    require(not value["category_routes"] or kind in {"category_split", "category_merge", "restore"},
            "unexpected_category_routes")
    for prefix in ("category", "leaf"):
        routes = value[prefix + "_routes"]
        if kind == prefix + "_split":
            require(len(routes) == 1 and len(routes[0]["targets"]) >= 2, "invalid_structure_shape")
        if kind == prefix + "_merge" or (prefix == "leaf" and kind == "deduplicate"):
            minimum = 1 if kind == "deduplicate" else 2
            require(len(routes) >= minimum and all(len(row["targets"]) == 1 for row in routes),
                    "invalid_structure_shape")
            require(len({canonical(row["targets"][0]) for row in routes}) == 1,
                    "invalid_structure_shape")
    if kind == "restore":
        sha(value["restore_from"])
    else:
        require(value["restore_from"] is None, "unexpected_restore_from")
    return value


class _Boundary:
    """Authorize before looking at definitions, bodies, or evidence metadata."""
    def __init__(self, service, state, cat, projects):
        self.service, self.state, self.cat = service, state, cat
        self.projects = set(projects)
        self.bindings = {}
        for (kind, _), row in cat["objects"].items():
            if kind == "binding" and self.visible(row):
                key = ref_key(row["definition"]["ref"])
                require(key not in self.bindings, "binding_conflict")
                self.bindings[key] = row
        self.object_cache = set()
        self.dependency_cache = {}

    def visible(self, row):
        return (row["scope"]["project"] in self.projects and
                self.service._visible(self.state, row))

    def entry(self, raw, current=False):
        ref = reference(raw)
        require(ref["knowledge_space"] == self.cat["space"], "unavailable")
        key = ref["id"], ref["revision"]
        entry = self.state["entries"].get(key)
        require(entry is not None and self.visible(entry), "unavailable")
        heads = self.state["heads"].get(key[0], ())
        require(bool(heads), "unavailable")
        for revision in heads:
            head = self.state["entries"].get((key[0], revision))
            require(head is not None and self.visible(head) and head["scope"] == entry["scope"],
                    "unavailable")
        if current:
            control = self.service._overlay(self.state, entry)
            require(set(heads) == {key[1]} and key[0] not in self.state.get("routes", {})
                    and control.get("lifecycle") == "active" and not control.get("disputes")
                    and not entry["meta"].get("dispute_refs"), "stale_structure_leaf")
        return entry

    def target(self, ref):
        """An explicitly reviewed historical target stays exact, never latest."""
        entry = self.entry(ref)
        heads = self.state["heads"][entry["id"]]
        control = self.service._overlay(self.state, entry)
        route = self.state.get("routes", {}).get(entry["id"])
        require(len(heads) == 1 and not (route and route["source_revision"] == entry["revision"])
                and control.get("lifecycle") == "active" and not control.get("disputes")
                and not entry["meta"].get("dispute_refs"), "stale_structure_leaf")
        return entry

    def object(self, key, trail=()):
        row = self.cat["objects"].get(key)
        require(row is not None and self.visible(row), "unavailable")
        require(key not in trail and len(trail) <= _MAX_DEPTH, "structure_object_cycle_or_limit")
        if key in self.object_cache:
            return row
        for target in object_links(row["kind"], row["definition"]):
            linked = self.object(target, (*trail, key))
            if target[0] == "category":
                require(linked["scope"] == row["scope"], "structure_scope_mismatch")
        if row["kind"] == "binding":
            entry = self.entry(row["definition"]["ref"])
            require(entry["scope"] == row["scope"], "structure_scope_mismatch")
        self.object_cache.add(key)
        return row

    def binding(self, ref, required=False):
        row = self.bindings.get(ref_key(ref))
        require(row is not None or not required, "structure_binding_required")
        if row is not None:
            self.object(("binding", row["id"]))
        return row

    def dependencies(self, raw):
        root = ref_key(raw)
        if root in self.dependency_cache:
            return self.dependency_cache[root]
        seen, pending = set(), [raw]
        while pending:
            ref = pending.pop()
            key = ref_key(ref)
            if key in seen:
                continue
            seen.add(key)
            require(len(seen) <= _MAX_NODES, "structure_dependency_limit")
            self.entry(ref)
            binding = self.binding(ref)
            if binding:
                pending.extend(binding["definition"]["required_refs"])
        result = seen - {root}
        self.dependency_cache[root] = result
        return result


def _memberships(cat):
    members = {}
    for (kind, ident), row in cat["objects"].items():
        if kind == "category":
            parent = row["definition"]["parent_id"]
            if parent is not None:
                members.setdefault(parent, set()).add(("category", ident))
        elif kind == "binding":
            parent = row["definition"]["category_id"]
            if parent is not None:
                members.setdefault(parent, set()).add(("binding", *ref_key(row["definition"]["ref"])))
    return members


def _objects(before, after, change):
    old, new = before.cat["objects"], after.cat["objects"]
    require(set(old) <= set(new), "structure_objects_must_be_preserved")
    for key, row in before.cat.get("history", {}).items():
        require(after.cat.get("history", {}).get(key) == row, "structure_history_must_be_preserved")
    edits = {}
    for edit in change["edits"]:
        require(type(edit) is dict and {"kind", "id", "base_revision", "definition"} <= set(edit)
                and not set(edit) - {"kind", "id", "base_revision", "definition", "scope"},
                "invalid_structure_edit")
        require(edit["kind"] in {"category", "binding", "view"}, "invalid_structure_edit")
        key = edit["kind"], valid_id(edit["id"])
        require(key not in edits, "invalid_structure_edit")
        edits[key] = edit
        original = old.get(key)
        require(edit["base_revision"] == (original["revision"] if original else None),
                "stale_base_revision")
        row = after.object(key)
        require(definition(key[0], edit["definition"]) == row["definition"], "structure_projection_mismatch")
        if "scope" in edit:
            require(edit["scope"] == row["scope"], "structure_scope_mismatch")
    previous_members, current_members = _memberships(before.cat), _memberships(after.cat)
    affected = {ident for ident in previous_members.keys() | current_members.keys()
                if previous_members.get(ident, set()) != current_members.get(ident, set())}
    for route in change["category_routes"]:
        previous_targets = before.cat.get("category_routes", {}).get(route["source"], {}).get("targets", [])
        if previous_targets != route["targets"]:
            affected.add(route["source"])
            affected.update(set(previous_targets) | set(route["targets"]))
    route_refs = {ref_key(ref) for route in change["leaf_routes"]
                  for ref in [route["source"], *route["targets"]]}
    for objects in (old, new):
        for (kind, _), row in objects.items():
            if kind == "binding" and ref_key(row["definition"]["ref"]) in route_refs:
                category_id = row["definition"]["category_id"]
                if category_id is not None:
                    affected.add(category_id)
    changed = []
    for key, row in new.items():
        original = old.get(key)
        if original == row:
            continue
        audit_only = (key[0] == "category" and key[1] in affected and original is not None
                      and row["definition"] == original["definition"]
                      and row["scope"] == original["scope"])
        require(key in edits or audit_only, "structure_undeclared_edit")
        require((row["kind"], row["id"]) == key, "structure_projection_mismatch")
        if audit_only and key not in edits:
            mutable = {"audit", "revision", "parent_revision", "change_count", "aliases", "structure_updated_at"}
            require(set(row) == set(original) and all(row[field] == original[field]
                    for field in row.keys() - mutable), "structure_undeclared_edit")
            _subset(row.get("aliases", []), [*original.get("aliases", []),
                    *original["definition"]["aliases"], original["definition"]["title"]],
                    "structure_undeclared_edit")
        after.object(key)
        if original:
            before.object(key)
            require(row["scope"] == original["scope"], "structure_scope_mismatch")
            require(row.get("parent_revision") == original["revision"], "stale_base_revision")
            _subset(original.get("aliases", []), row.get("aliases", []), "structure_aliases_lost")
            if key[0] == "binding":
                require(all(row["definition"].get(field) == value
                            for field, value in original["definition"].items() if field != "category_id"),
                        "structure_binding_identity_immutable")
            elif key[0] in {"category", "view"}:
                data, previous = row["definition"], original["definition"]
                _subset(previous["aliases"], [*data["aliases"], *row.get("aliases", [])],
                        "structure_aliases_lost")
                require(previous["title"] in [data["title"], *data["aliases"], *row.get("aliases", [])],
                        "structure_aliases_lost")
        else:
            require(row.get("parent_revision") is None, "stale_base_revision")
        changed.append({"kind": key[0], "id": key[1],
                        "before_revision": original["revision"] if original else None,
                        "after_revision": row["revision"]})
    # Inspect only authorized metadata. All selected bindings and their complete
    # prerequisite closure must be usable, even when not mentioned in the edit.
    for key, row in new.items():
        if not after.visible(row):
            continue
        after.object(key)
        if key[0] == "binding":
            after.dependencies(row["definition"]["ref"])
    return sorted(changed, key=lambda row: (row["kind"], row["id"]))


def _historical_changes(state):
    for row in state.get("snapshot", {}).get("events", []):
        event = row["event"]
        if event.get("type") == "publication_activate" and "maintenance" in event:
            yield event["maintenance"]["change"]


def _category_graph(before, after, change):
    old = before.cat.get("category_routes", {})
    new = after.cat.get("category_routes", {})
    declared = {row["source"]: row["targets"] for row in change["category_routes"]}
    require(set(old) <= set(new), "structure_routes_must_be_preserved")
    require(set(new) - set(old) <= set(declared), "structure_undeclared_route")
    for source, route in new.items():
        require(type(route) is dict and set(route) == {"targets", "reason", "proposal_id"},
                "invalid_structure_routes")
        if source in declared:
            require(route["targets"] == declared[source], "structure_projection_mismatch")
        else:
            require(route == old[source], "structure_undeclared_route")
    require(set(declared) <= set(new), "structure_projection_mismatch")
    for source, targets in declared.items():
        original = before.object(("category", source))
        current = after.object(("category", source))
        require(original["scope"] == current["scope"], "structure_scope_mismatch")
        for target in targets:
            require(after.object(("category", target))["scope"] == original["scope"],
                    "structure_scope_mismatch")
        if change["kind"] != "restore":
            require(not old.get(source, {}).get("targets"), "stale_structure_category")
    graph, route_nodes = {}, set()
    for (kind, ident), row in after.cat["objects"].items():
        if kind != "category":
            continue
        graph.setdefault(ident, set())
        parent = row["definition"]["parent_id"]
        if parent:
            parent_row = after.cat["objects"].get(("category", parent))
            require(parent_row is not None and parent_row["scope"] == row["scope"], "unavailable")
            graph.setdefault(parent, set()).add(ident)
    # Clearing a route is compensating state, not erasure of its history.
    histories = [old, new]
    histories.extend({row["source"]: row for row in item["category_routes"]}
                     for item in _historical_changes(after.state))
    for routes in histories:
        for source, route in routes.items():
            row = after.cat["objects"].get(("category", source))
            require(row is not None, "unavailable")
            route_nodes.add(source)
            for target in route["targets"]:
                other = after.cat["objects"].get(("category", target))
                require(other is not None and row["scope"] == other["scope"], "unavailable")
                graph.setdefault(source, set()).add(target)
                route_nodes.add(target)
    _bounded_graph(graph, "category_cycle_or_limit")
    # Hidden components are checked structurally above, without returning their
    # metadata. Visible historical entrances may not lead to a hidden endpoint.
    for ident in route_nodes:
        row = after.cat["objects"][("category", ident)]
        if after.visible(row):
            pending, seen = [ident], set()
            while pending:
                node = pending.pop()
                if node in seen:
                    continue
                seen.add(node)
                after.object(("category", node))
                pending.extend(graph.get(node, ()))
    return graph, route_nodes


def _category_members(before, after, change):
    if change["kind"] not in {"category_split", "category_merge"}:
        return []
    declared = {row["source"]: set(row["targets"]) for row in change["category_routes"]}
    targets = set().union(*declared.values())
    require(not set(declared) & targets, "invalid_structure_shape")
    for key, row in before.cat["objects"].items():
        if key[0] != "binding":
            continue
        source = row["definition"]["category_id"]
        dest = after.cat["objects"][key]["definition"]["category_id"]
        if source in declared:
            before.object(key)
            after.object(key)
            require(dest in declared[source], "structure_membership_incomplete")
        elif dest != source:
            raise KBError("structure_membership_unrelated")
    for key, row in after.cat["objects"].items():
        if key[0] == "binding" and key not in before.cat["objects"]:
            require(row["definition"]["category_id"] not in targets, "structure_membership_unrelated")
    retained_children = []
    for key, row in before.cat["objects"].items():
        if key[0] != "category":
            continue
        source = row["definition"]["parent_id"]
        destination = after.cat["objects"][key]["definition"]["parent_id"]
        if source not in declared:
            if source != destination and destination in targets:
                raise KBError("structure_membership_unrelated")
            continue
        before.object(key)
        after.object(key)
        if destination in declared[source]:
            continue
        # Cross-reference routes do not erase the retained category index. A
        # child may stay at that index only when its source definition and its
        # direct parent link are unchanged; report this explicit retained path.
        source_before = before.object(("category", source))
        source_after = after.object(("category", source))
        require(destination == source and source_before["definition"] == source_after["definition"],
                "structure_child_placement_required")
        retained_children.append({"source": source, "child": key[1]})
    return sorted(retained_children, key=lambda row: (row["source"], row["child"]))


def _leaf_graph(boundary, change):
    graph = {}
    for source, route in boundary.state.get("routes", {}).items():
        graph.setdefault((source, route["source_revision"]), set()).update(
            (ref["id"], ref["revision"]) for ref in route["targets"])
    # Include retained activations as well as the current projection, so an
    # ancestor cannot disappear because a later projection replaced a map key.
    for row in boundary.state.get("snapshot", {}).get("events", []):
        event = row["event"]
        if event.get("type") == "relation_apply":
            for source in event["sources"]:
                graph.setdefault((source["id"], source["revision"]), set()).update(
                    (target["id"], target["revision"]) for target in event["targets"])
    for historical in _historical_changes(boundary.state):
        for route in historical["leaf_routes"]:
            source = ref_key(route["source"])
            require(source[0] == boundary.cat["space"], "unavailable")
            require(all(ref_key(ref)[0] == boundary.cat["space"] for ref in route["targets"]),
                    "unavailable")
            graph.setdefault(source[1:], set()).update(ref_key(ref)[1:] for ref in route["targets"])
    previous_nodes = set(graph)
    previous_nodes.update(node for nodes in graph.values() for node in nodes)
    for route in change["leaf_routes"]:
        key = ref_key(route["source"])[1:]
        require(key not in graph, "stale_structure_leaf")
        graph[key] = {ref_key(ref)[1:] for ref in route["targets"]}
    _bounded_graph(graph, "relation_cycle_or_limit")
    for source, targets in graph.items():
        original = boundary.state["entries"].get(source)
        require(original is not None, "unavailable")
        for target in targets:
            entry = boundary.state["entries"].get(target)
            require(entry is not None and entry["scope"] == original["scope"], "unavailable")
            # A historical target narrowing must invalidate its old entrance,
            # even if its original revision remains visible.
            heads = boundary.state["heads"].get(target[0], ())
            require(bool(heads) and all(
                boundary.state["entries"].get((target[0], rev), {}).get("scope") == entry["scope"]
                for rev in heads), "unavailable")
        if boundary.visible(original):
            pending, seen = [source], set()
            while pending:
                key = pending.pop()
                if key in seen:
                    continue
                seen.add(key)
                ref = _ref(boundary.cat["space"], key)
                boundary.entry(ref)
                boundary.dependencies(ref)
                # Inherited lifecycle/dispute restrictions remain authoritative
                # without preventing category maintenance or compensation.
                # Fresh route sources/targets are checked by _leaf_changes.
                pending.extend(graph.get(key, ()))
    return graph, previous_nodes


def _hard_conditions(entry, binding):
    meta = entry["meta"]
    result = {name: meta.get(name, [] if name != "extensions" else {}) for name in _META_CONDITIONS}
    for name, value in list(result.items()):
        if type(value) is list:
            result[name] = [item.decode("utf-8") for item in sorted(_items(value))]
    if binding:
        data = binding["definition"]
        result["applicability"] = {key: sorted(value) if value is not None else None
                                   for key, value in data["applicability"].items()}
    else:
        result["applicability"] = {"project_ids": None, "task_types": None}
    return result


def _source_ids(entry):
    evidence = entry["meta"].get("evidence_refs", [])
    if not evidence:
        return None
    sources = set()
    for row in evidence:
        source = row.get("source_id")
        if (type(source) is not str or not source.strip()
                or source.strip().casefold() in {"unknown", "unspecified", "n/a", "none", "null"}
                or row.get("available", True) is not True or row.get("missing", False) is not False):
            return None
        sources.add(source)
    return frozenset(sources)


def _require_same_sources(entries):
    identities = [_source_ids(entry) for entry in entries]
    require(bool(identities) and all(identities) and len(set(identities)) == 1,
            "structure_independent_or_unknown_source")


def _preserve(before, after, source, target):
    old, new = before.entry(source), after.target(target)
    require(old["scope"] == new["scope"], "structure_scope_mismatch")
    sm, tm = old["meta"], new["meta"]
    for field in ("preconditions", "excluded_conditions", "required_extensions"):
        _subset(sm.get(field, []), tm.get(field, []), "structure_conditions_lost")
    for field in ("platforms", "project_ids"):
        _restricted(sm.get(field, []), tm.get(field, []))
    for field in ("component_versions", "extensions"):
        require(sm.get(field, {}) == tm.get(field, {}), "structure_conditions_changed")
    for field in ("tested_scope", "verified_scope"):
        # Uninterpreted scope claims cannot be broadened by structural editing.
        require(sm.get(field, []) == tm.get(field, []), "structure_verification_changed")
    require(sm.get("verification") in _LEVEL and tm.get("verification") in _LEVEL and
            _LEVEL[tm["verification"]] <= _LEVEL[sm["verification"]], "structure_verification_upgraded")
    _subset(sm.get("evidence_refs", []), tm.get("evidence_refs", []), "structure_evidence_lost")
    sb, tb = before.binding(source), after.binding(target, required=True)
    if sb:
        sd, td = sb["definition"], tb["definition"]
        for field in ("project_ids", "source_project_ids"):
            _subset(sd[field], td[field], "structure_project_provenance_lost")
        for field in ("project_ids", "task_types"):
            _restricted(sd["applicability"][field], td["applicability"][field])
        require({ref_key(ref) for ref in sd["required_refs"]} <=
                {ref_key(ref) for ref in td["required_refs"]}, "structure_dependencies_lost")
    before.dependencies(source)
    after.dependencies(target)


def _leaf_changes(before, after, change, previous_nodes):
    sources, targets, routes = {}, {}, change["leaf_routes"]
    for route in routes:
        source = route["source"]
        key = ref_key(source)
        entry = before.entry(source, current=True)
        require(entry["id"] not in {value["id"] for value in sources.values()},
                "invalid_structure_shape")
        sources[key] = source
        for target in route["targets"]:
            tkey = ref_key(target)
            targets[tkey] = target
            after.target(target)
            _preserve(before, after, source, target)
    require(not {key[1] for key in sources} & {key[1] for key in targets}, "invalid_structure_shape")
    require(len({key[1] for key in targets}) == len(targets), "invalid_structure_shape")
    for key, target in targets.items():
        entry = after.target(target)
        require(key[1:] not in previous_nodes and not entry.get("parent_revisions"),
                "structure_new_target_required")
    source_entries = [before.entry(ref) for ref in sources.values()]
    if routes:
        require(len({canonical(entry["scope"]) for entry in source_entries} |
                    {canonical(after.entry(ref)["scope"]) for ref in targets.values()}) == 1,
                "structure_scope_mismatch")
    if change["kind"] in {"leaf_merge", "deduplicate"}:
        hard = [canonical(_hard_conditions(entry, before.binding(ref)))
                for entry, ref in zip(source_entries, sources.values())]
        require(len(set(hard)) == 1, "structure_conditions_conflict")
        _require_same_sources([*source_entries, *(after.entry(ref) for ref in targets.values())])
    if change["kind"] == "deduplicate":
        target = next(iter(targets.values()))
        entry = after.entry(target)
        originals = [*source_entries, entry]
        require(all(item["body"].strip() for item in originals) and
                len({item["body"] for item in originals}) == 1, "structure_not_duplicate")
        require(all(item["meta"].get("preconditions") for item in originals),
                "structure_duplicate_conditions_unknown")
        signatures = [canonical(_hard_conditions(item, boundary.binding(ref)))
                      for boundary, item, ref in
                      [(before, item, ref) for item, ref in zip(source_entries, sources.values())]
                      + [(after, entry, target)]]
        require(len(set(signatures)) == 1, "structure_not_duplicate")
    # Original entities and their global aliases stay in Service. Their exact
    # routed revisions retain the navigation entrance; copying aliases onto a
    # different target entity would violate Service's global alias uniqueness.
    if change["kind"] == "generalize":
        evidence = change["evidence"]
        require(bool(evidence["source_refs"]), "structure_generalization_sources_required")
        declared = {ref_key(ref): ref for ref in evidence["source_refs"]}
        require(set(sources) <= set(declared), "structure_generalization_sources_required")
        if routes:
            # A routed generalization cannot collapse independent or unknown
            # observations under a different operation name. Summaries across
            # sources use a new binding without routes and keep explicit refs.
            _require_same_sources([*(before.entry(ref) for ref in declared.values()),
                                   *(after.entry(ref) for ref in targets.values())])
        if not targets:
            excluded = set(declared) | {ref_key(ref) for ref in evidence["counterexamples"]}
            for key in set(after.cat["objects"]) - set(before.cat["objects"]):
                row = after.cat["objects"][key]
                if key[0] == "binding" and after.visible(row):
                    ref = row["definition"]["ref"]
                    if ref_key(ref) not in excluded:
                        targets[ref_key(ref)] = ref
        require(bool(targets), "structure_generalization_target_required")
        necessary = set(declared) | {ref_key(ref) for ref in evidence["counterexamples"]}
        for ref in [*evidence["source_refs"], *evidence["counterexamples"]]:
            necessary.update(before.dependencies(ref))
        for key, target in targets.items():
            entry = after.target(target)
            require(key not in necessary and key[1:] not in previous_nodes
                    and not entry.get("parent_revisions"), "structure_new_target_required")
            for ref in evidence["source_refs"]:
                _preserve(before, after, ref, target)
            binding = after.binding(target, required=True)
            require(necessary <= {ref_key(ref) for ref in binding["definition"]["required_refs"]},
                    "structure_generalization_dependencies_required")
            after.dependencies(target)
        sources.update(declared)
    return sources, targets


def validate_change(service, state, before_cat, after_cat, policy, change) -> dict:
    """Return a visible deterministic impact report; reject with a bare KBError.

    Inputs must be projections of the same locked current state. ReviewPolicy is
    installation-owned, never a request field. This function does not approve or
    activate the proposed change and does not assess semantic equivalence.
    """
    service._profile(state, "write")
    require(type(policy) is ReviewPolicy and policy.active and
            service.context.caller == policy.owner == state["policy"]["owner"],
            "untrusted_review_policy")
    require(bool(policy.projects), "unavailable")
    require(before_cat["space"] is not None and before_cat["space"] == after_cat["space"],
            "structure_space_mismatch")
    change = _change(change)
    before = _Boundary(service, state, before_cat, policy.projects)
    after = _Boundary(service, state, after_cat, policy.projects)
    evidence = change["evidence"]
    dependencies = set()
    for ref in [*evidence["source_refs"], *evidence["counterexamples"]]:
        before.entry(ref)
        dependencies.update(before.dependencies(ref))
        after.entry(ref)
        dependencies.update(after.dependencies(ref))
    if change["kind"] == "restore":
        activated = next((row["event"] for row in state.get("snapshot", {}).get("events", [])
                          if row["event"].get("type") == "publication_activate" and
                          row["event"].get("publication_revision") == change["restore_from"]), None)
        require(activated is not None and bool(set(activated["scope_projects"]) & set(policy.projects)),
                "unavailable")
    changed = _objects(before, after, change)
    _, category_nodes = _category_graph(before, after, change)
    retained_children = _category_members(before, after, change)
    graph, previous_nodes = _leaf_graph(after, change)
    sources, targets = _leaf_changes(before, after, change, previous_nodes)
    for ref in [*sources.values(), *targets.values()]:
        dependencies.update(after.dependencies(ref))
    # Forks are included: being disputed never makes a current revision vanish.
    # Exclude only the exact routed source, not every head with the same ID.
    for eid, heads in state["heads"].items():
        for revision in heads:
            entry = state["entries"][(eid, revision)]
            if not after.visible(entry) or (eid, revision) in graph:
                continue
            ref = _ref(after_cat["space"], (eid, revision))
            after.entry(ref)
            after.binding(ref, required=True)
            dependencies.update(after.dependencies(ref))
    visible_routes = []
    for key in sorted(graph):
        entry = state["entries"][key]
        if after.visible(entry):
            visible_routes.append({"source": _ref(after_cat["space"], key),
                                   "targets": [_ref(after_cat["space"], child)
                                               for child in sorted(graph[key])]})
    return {"schema": "structure-validation/1", "state": "validated", "kind": change["kind"],
            "execution_authorized": False, "review_required": True,
            "objects": changed,
            "category_routes": copy.deepcopy(change["category_routes"]),
            "retained_category_children": retained_children,
            "historical_category_ids": sorted(ident for ident in category_nodes
                if after.visible(after_cat["objects"][("category", ident)])),
            "leaf_routes": copy.deepcopy(change["leaf_routes"]),
            "historical_leaf_routes": visible_routes,
            "sources": [copy.deepcopy(sources[key]) for key in sorted(sources)],
            "targets": [copy.deepcopy(targets[key]) for key in sorted(targets)],
            "required_refs": [dict(zip(("knowledge_space", "id", "revision"), key))
                              for key in sorted(dependencies)],
            "evidence": copy.deepcopy(evidence), "restore_from": change["restore_from"],
            "preserved": {"originals": True, "bindings": True, "permissions": True,
                          "conditions": True, "evidence": True, "independent_ids": True},
            "verification_upgraded": False}


def duplicate_candidates(service, state, cat, projects, limit=20) -> dict:
    """Exact body/condition candidates only; never infers independent validation.

    Groups carry exact references and one of same_source,
    independent_observations, or source_unknown. These labels use declared
    source IDs, not verified observation independence. Overlapping but unequal
    source sets remain source_unknown. No candidate changes verification.
    """
    profile = service._profile(state)
    require(type(limit) is int and 1 <= limit <= 100, "invalid_limit")
    require(type(projects) in (tuple, list) and bool(projects), "invalid_projects")
    for project in projects:
        logical_name(project)
    require(set(projects) <= set(profile["projects"]), "unavailable")
    boundary = _Boundary(service, state, cat, projects)
    buckets = {}
    for eid, heads in sorted(state["heads"].items()):
        if len(heads) != 1:
            continue
        revision = next(iter(heads))
        entry = state["entries"][(eid, revision)]
        if not boundary.visible(entry):
            continue
        ref = _ref(cat["space"], (eid, revision))
        try:
            boundary.entry(ref, current=True)
            binding = boundary.binding(ref)
            boundary.dependencies(ref)
        except KBError:
            continue
        if not entry["body"].strip():
            continue
        fingerprint = digest(canonical({"scope": entry["scope"], "body": entry["body"],
                                        "conditions": _hard_conditions(entry, binding),
                                        "required_refs": sorted(boundary.dependencies(ref))}))
        buckets.setdefault(fingerprint, []).append((ref, _source_ids(entry)))
    groups = []
    for fingerprint in sorted(buckets):
        rows = buckets[fingerprint]
        if len(rows) < 2:
            continue
        by_source, unknown = {}, []
        for ref, sources in rows:
            if sources:
                by_source.setdefault(sources, []).append(ref)
            else:
                unknown.append(ref)
        for identity in sorted(by_source, key=lambda value: tuple(sorted(value))):
            refs = by_source[identity]
            if len(refs) >= 2:
                groups.append({"classification": "same_source", "refs": copy.deepcopy(refs),
                               "basis": "declared_source_ids", "independence_verified": False,
                               "automatic_apply": False, "verification_upgraded": False})
        identities = list(by_source)
        if unknown or len(identities) > 1:
            independent = not unknown and all(not left & right for i, left in enumerate(identities)
                                              for right in identities[i + 1:])
            groups.append({"classification": "independent_observations" if independent else "source_unknown",
                           "refs": [copy.deepcopy(ref) for ref, _ in rows],
                           "basis": "declared_source_ids", "independence_verified": False,
                           "automatic_apply": False, "verification_upgraded": False})
    return {"state": "candidates_only", "groups": groups[:limit], "more": len(groups) > limit,
            "basis": "declared_source_ids", "independence_verified": False,
            "automatic_apply": False, "independent_evidence_preserved": True,
            "verification_upgraded": False, "execution_authorized": False}
