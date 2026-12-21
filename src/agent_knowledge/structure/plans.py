"""Pure structure planning over controller-authorized, frozen in-memory states.

No Store reads, writes, clocks or random IDs. The controller supplies the same
ISO recorded_at when preparing and reviewing a proposal, and supplies the
historical publication SHA when requesting compensation.
"""
from __future__ import annotations

import copy
import uuid

from agent_knowledge.catalog.service import Catalog
from agent_knowledge.catalog.contract import (SCHEMA as CATALOG_SCHEMA, MAX_OBJECTS, MAX_HISTORY,
                               MAX_DEPENDENCIES, definition, object_links,
                               reference, ref_key, require, scope, sha)
from agent_knowledge.records.metadata_audit import actor_for, create_audit, timestamp
from agent_knowledge.records.model import logical_name, valid_id
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.structure.contract import MAX_EDITS, MAX_REFS, clean_change

_INHERITED = ("project_ids", "source_project_ids", "applicability", "required_refs")
_MAX_RECORDS = 384  # Shared maintenance bundle limit, including audit-only rows.


def _projects(projects):
    require(type(projects) in (tuple, list) and 0 < len(projects) <= 64,
            "invalid_review_policy")
    for project in projects:
        require(type(project) is str, "invalid_review_policy")
        logical_name(project)
    require(len(set(projects)) == len(projects), "invalid_review_policy")
    return set(projects)


def _capacity(cat):
    require(len(cat["objects"]) <= MAX_OBJECTS and len(cat["history"]) <= MAX_HISTORY,
            "catalog_capacity")


def _binding_indexes(cat):
    exact, entities = {}, {}
    for (kind, _), row in sorted(cat["objects"].items()):
        if kind != "binding":
            continue
        key = ref_key(row["definition"]["ref"])
        require(key not in exact, "binding_conflict")
        exact[key] = row
        entities.setdefault(key[:2], []).append(row)
    return exact, entities


def _inherited(rows, assigned_scope):
    """Current bindings must agree; historical snapshots never supply conditions."""
    if not rows:
        return {"project_ids": [], "source_project_ids": [],
                "applicability": {"project_ids": None, "task_types": None}, "required_refs": []}
    require(all(row["scope"] == assigned_scope for row in rows), "binding_scope_conflict")
    first = {field: rows[0]["definition"][field] for field in _INHERITED}
    require(all(all(row["definition"][field] == first[field] for field in _INHERITED)
                for row in rows), "binding_conditions_conflict")
    return copy.deepcopy(first)


def _members(objects):
    result = {}
    for (kind, object_id), row in objects.items():
        data = row["definition"]
        if kind == "category" and data["parent_id"] is not None:
            result.setdefault(data["parent_id"], set()).add(("category", object_id))
        elif kind == "binding" and data["category_id"] is not None:
            result.setdefault(data["category_id"], set()).add(("binding", *ref_key(data["ref"])))
    return result


def _route_impacts(state, cat, objects, change):
    """Comparison-only routing metadata for every affected category.

    Include removed as well as added endpoints, and both binding placements
    when a route and relocation occur together. Identical routes are no-ops.
    None of this metadata becomes an extra Catalog record field.
    """
    before, after = {}, {}

    def add(categories, previous, following):
        for category_id in categories:
            before.setdefault(category_id, []).append(previous)
            after.setdefault(category_id, []).append(following)

    for route in change["category_routes"]:
        source = route["source"]
        old_targets = cat.get("category_routes", {}).get(source, {}).get("targets", [])
        targets = route["targets"]
        if old_targets == targets:
            continue
        add({source, *old_targets, *targets},
            ("category", source, tuple(old_targets)),
            ("category", source, tuple(targets)))

    old_bindings, _ = _binding_indexes(cat)
    new_bindings, _ = _binding_indexes(dict(cat, objects=objects))
    for route in change["leaf_routes"]:
        source = ref_key(route["source"])
        targets = tuple(ref_key(ref) for ref in route["targets"])
        previous_route = state.get("routes", {}).get(source[1])
        previous, old_refs = ("leaf",), ()
        if previous_route is not None:
            old_revision = previous_route.get("source_revision")
            require(old_revision is not None, "structure_route_conflict")
            old_source = (cat["space"], source[1], old_revision)
            old_targets = tuple((cat["space"], ref["id"], ref["revision"])
                                for ref in previous_route["targets"])
            previous = ("leaf", old_source, old_targets)
            old_refs = (old_source, *old_targets)
        following = ("leaf", source, targets)
        if previous == following:
            continue
        categories = set()
        for ref in (*old_refs, source, *targets):
            for bindings in (old_bindings, new_bindings):
                binding = bindings.get(ref)
                if binding is not None and binding["definition"]["category_id"] is not None:
                    categories.add(binding["definition"]["category_id"])
        add(categories, previous, following)
    return ({key: sorted(value) for key, value in before.items()},
            {key: sorted(value) for key, value in after.items()})


def _check_entry(reader, state, cat, ref, projects):
    entry = reader._entry(state, cat, ref)
    require(entry["scope"]["project"] in projects, "publication_scope_incomplete")
    require(all(state["entries"][(entry["id"], rev)]["scope"]["project"] in projects
                for rev in state["heads"].get(entry["id"], ())), "publication_scope_incomplete")
    return entry


def _check_context(reader, state, cat, roots, refs, projects):
    """Check the complete semantic closure, including unchanged ancestors."""
    pending, seen = list(roots), set()
    ref_pending, ref_seen = list(refs), set()
    exact, _ = _binding_indexes(cat)
    while pending or ref_pending:
        if pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            row = cat["objects"].get(key)
            require(row is not None and row["scope"]["project"] in projects,
                    "publication_scope_incomplete")
            require(reader._visible(state, cat, row), "unavailable")
            for target in object_links(row["kind"], row["definition"]):
                linked = cat["objects"].get(target)
                require(linked is not None, "unavailable")
                # A structural category relationship cannot change scope.
                if target[0] == "category":
                    require(linked["scope"] == row["scope"], "structure_scope_conflict")
                pending.append(target)
            if row["kind"] == "binding":
                data = row["definition"]
                entry = _check_entry(reader, state, cat, data["ref"], projects)
                require(row["scope"] == entry["scope"], "binding_scope_conflict")
                ref_pending.extend([data["ref"], *data["required_refs"]])
        else:
            ref = ref_pending.pop()
            key = ref_key(ref)
            if key in ref_seen:
                continue
            ref_seen.add(key)
            _check_entry(reader, state, cat, ref, projects)
            binding = exact.get(key)
            if binding:
                pending.append(("binding", binding["id"]))


def prepare_records(service, state, cat, policy, change, recorded_at):
    """Prepare stable Catalog records without mutating any supplied object.

    policy is the controller-validated ReviewPolicy. All requested edits are
    projected together before graph validation, including audit-only parents
    and categories affected by category or exact leaf routing changes.
    The return value contains no membership fields or transaction metadata.
    """
    change = clean_change(change)
    now = timestamp(recorded_at)
    projects = _projects(policy.projects)
    require(cat["space"] is not None, "catalog_not_initialized")
    _capacity(cat)
    reader = Catalog(service)
    _, entities = _binding_indexes(cat)
    objects, changed = dict(cat["objects"]), {}
    requested = []
    for edit in change["edits"]:
        kind, object_id = edit["kind"], edit["id"]
        key = kind, object_id
        requested.append(key)
        old = cat["objects"].get(key)
        require(edit["base_revision"] == (old["revision"] if old else None),
                "stale_base_revision")
        if old:
            reader._lookup(state, cat, kind, object_id)
        data = copy.deepcopy(edit["definition"])
        if kind == "binding":
            assigned = copy.deepcopy(_check_entry(reader, state, cat, data["ref"], projects)["scope"])
            if old:
                require(all(data[field] == old["definition"][field]
                            for field in data if field != "category_id"), "binding_identity_immutable")
            else:
                sources = entities.get(ref_key(data["ref"])[:2], [])
                if sources:
                    inherited = _inherited(sources, assigned)
                    require(all(data[field] == inherited[field] for field in _INHERITED),
                            "binding_conditions_immutable")
        else:
            assigned = copy.deepcopy(old["scope"]) if old else scope(edit["scope"])
        scope(assigned)
        require(assigned["project"] in projects, "publication_scope_incomplete")
        require(service._visible(state, {"scope": assigned}), "unavailable")
        if old:
            require(assigned == old["scope"], "scope_change_requires_maintenance")
        if old is not None and data == old["definition"]:
            continue
        row = {"schema": CATALOG_SCHEMA, "kind": kind, "id": object_id,
               "stage": "candidate", "definition": data, "scope": assigned,
               "parent_revision": old["revision"] if old else None}
        # Visibility expects a revision even before the final audit is hashed.
        row["revision"] = old["revision"] if old else "0" * 64
        changed[key] = row
        objects[key] = row

    before, after = _members(cat["objects"]), _members(objects)
    routes_before, routes_after = _route_impacts(state, cat, objects, change)
    affected = {key for key in before.keys() | after.keys()
                if before.get(key, set()) != after.get(key, set())}
    affected.update(routes_before)
    for object_id in sorted(affected):
        key = "category", object_id
        require(key in objects, "unavailable")
        if key not in changed:
            changed[key] = copy.deepcopy(objects[key])
            changed[key]["parent_revision"] = objects[key]["revision"]
            objects[key] = changed[key]

    projected = dict(cat, objects=objects)
    require(len(changed) <= _MAX_RECORDS, "structure_capacity")
    require(len(objects) <= MAX_OBJECTS and len(cat["history"]) + len(changed) <= MAX_HISTORY,
            "catalog_capacity")
    roots = set(requested) | set(changed)
    refs = change["evidence"]["source_refs"] + change["evidence"]["counterexamples"]
    for route in change["category_routes"]:
        source = objects.get(("category", route["source"]))
        require(source is not None, "unavailable")
        roots.add(("category", route["source"]))
        for target in route["targets"]:
            row = objects.get(("category", target))
            require(row is not None and row["scope"] == source["scope"], "structure_scope_conflict")
            roots.add(("category", target))
    for route in change["leaf_routes"]:
        source = _check_entry(reader, state, projected, route["source"], projects)
        refs.append(route["source"])
        for target in route["targets"]:
            entry = _check_entry(reader, state, projected, target, projects)
            require(entry["scope"] == source["scope"], "structure_scope_conflict")
            refs.append(target)
    for key in sorted(roots):
        reader._validate_graph(state, projected, objects[key])
    _check_context(reader, state, projected, roots, refs, projects)

    records = []
    for key, row in sorted(changed.items()):
        old = cat["objects"].get(key)
        kind, object_id = key
        data = row["definition"]
        category_change = kind == "category" and object_id in affected
        parent_meta = old["definition"] if old else None
        audit_meta = data
        if category_change:
            # Comparison-only data: never add these fields to Catalog records.
            audit_meta = {"definition": data, "members": sorted(after.get(object_id, set())),
                          "routes": routes_after.get(object_id, [])}
            if old:
                parent_meta = {"definition": old["definition"],
                               "members": sorted(before.get(object_id, set())),
                               "routes": routes_before.get(object_id, [])}
        parents = [{"body": "", "meta": parent_meta, "audit": old["audit"]}] if old else []
        actor = actor_for(service.context.caller, "revise" if old else "submit",
                          adapter_identity=service.actor_identity)
        row["audit"] = create_audit("", audit_meta, parents, actor, now)
        # Keep the controller's exact spelling (including Z or a UTC offset).
        row["audit"]["recorded_at"] = recorded_at
        row["change_count"] = old["change_count"] + 1 if old else 0
        aliases = list(data.get("aliases", []))
        if old:
            aliases.extend(old["aliases"])
            aliases.extend(old["definition"].get("aliases", []))
            if "title" in old["definition"]:
                aliases.append(old["definition"]["title"])
        row["aliases"] = sorted(set(aliases))
        if kind in {"category", "view"}:
            fields = ("parent_id", "includes", "excludes") if kind == "category" else ("selector",)
            structural = old is None or category_change or any(
                data[field] != old["definition"][field] for field in fields)
            row["structure_updated_at"] = recorded_at if structural else old["structure_updated_at"]
        row.pop("revision", None)
        row["revision"] = digest(canonical(row))
        records.append(row)
    return records


def _frozen_entry(state, cat, ref, projects):
    ref = reference(ref)
    require(ref["knowledge_space"] == cat["space"], "unavailable")
    entry = state["entries"].get((ref["id"], ref["revision"]))
    require(entry is not None and entry["scope"]["project"] in projects,
            "publication_scope_incomplete")
    require(all(state["entries"][(ref["id"], rev)]["scope"]["project"] in projects
                for rev in state["heads"].get(ref["id"], ())), "publication_scope_incomplete")
    return entry


def compensation_change(state, cat, historical_state, historical_cat, projects,
                        fallback_category_id, max_pending=64, *, restore_from):
    """Restore historical placement while retaining all current bodies and forks.

    Inputs, including historical exact refs and catalog paths, must already be
    authorized by the controller against CURRENT visibility. This helper has
    no caller/profile: existence and project checks are not authorization.
    Historical bindings are consulted only at historical heads. Current binding
    conditions must agree before inheritance; uncertainty about placement goes
    to the existing same-scope fallback. Historical route targets are restored
    exactly; placement must remain direct in the resulting route map. The
    publication SHA is mandatory.
    """
    projects = _projects(projects)
    sha(restore_from)
    valid_id(fallback_category_id)
    require(type(max_pending) is int and 0 <= max_pending <= MAX_REFS, "invalid_pending_limit")
    require(cat["space"] is not None and cat["space"] == historical_cat["space"], "unavailable")
    _capacity(cat)
    _capacity(historical_cat)
    fallback = cat["objects"].get(("category", fallback_category_id))
    require(fallback is not None and fallback["scope"]["project"] in projects, "fallback_unavailable")
    edits, routes, restored = [], [], dict(cat["objects"])
    restored_routes = {source: list(route["targets"])
                       for source, route in cat.get("category_routes", {}).items()}
    for key, historical in sorted(historical_cat["objects"].items()):
        if key[0] != "category" or historical["scope"]["project"] not in projects:
            continue
        current = cat["objects"].get(key)
        require(current is not None and current["scope"] == historical["scope"],
                "restore_category_conflict")
        data = definition("category", historical["definition"])
        if data != current["definition"]:
            edits.append({"kind": "category", "id": current["id"],
                          "base_revision": current["revision"], "definition": data})
        restored[key] = dict(current, definition=data)
        targets = list(historical_cat.get("category_routes", {}).get(current["id"], {}).get("targets", []))
        if restored_routes.get(current["id"], []) != targets:
            routes.append({"source": current["id"], "targets": targets})
        restored_routes[current["id"]] = targets

    exact, entities = _binding_indexes(cat)
    historical_exact, _ = _binding_indexes(historical_cat)
    planned_exact = dict(exact)
    source_refs, pending_count = [], 0
    for entry_id, heads in sorted(state["heads"].items()):
        for revision in sorted(heads):
            ref = {"knowledge_space": cat["space"], "id": entry_id, "revision": revision}
            entry = state["entries"][(entry_id, revision)]
            if entry["scope"]["project"] not in projects:
                continue
            # Legacy entity routes and other revisions do not hide this head.
            route = state.get("routes", {}).get(entry_id)
            if route is not None and route.get("source_revision") == revision:
                continue
            _frozen_entry(state, cat, ref, projects)
            key = ref_key(ref)
            current = exact.get(key)
            if current:
                require(current["scope"] == entry["scope"], "binding_scope_conflict")
                data = copy.deepcopy(current["definition"])
            else:
                data = {"ref": ref, "category_id": None,
                        **_inherited(entities.get(key[:2], []), entry["scope"])}

            historical_heads = historical_state["heads"].get(entry_id, ())
            destinations = set()
            complete = bool(historical_heads)
            for old_revision in sorted(historical_heads):
                old_ref = {"knowledge_space": cat["space"], "id": entry_id, "revision": old_revision}
                _frozen_entry(historical_state, historical_cat, old_ref, projects)
                _frozen_entry(state, cat, old_ref, projects)
                old_binding = historical_exact.get(ref_key(old_ref))
                if old_binding is None or old_binding["definition"]["category_id"] is None:
                    complete = False
                else:
                    destinations.add(old_binding["definition"]["category_id"])
            if historical_heads:
                target = next(iter(destinations)) if complete and len(destinations) == 1 else None
            elif current:
                target = data["category_id"]
            else:
                destinations = {row["definition"]["category_id"]
                                for row in entities.get(key[:2], [])}
                target = next(iter(destinations)) if len(destinations) == 1 else None
            category = restored.get(("category", target))
            if category is None or category["scope"] != entry["scope"]:
                require(fallback["scope"] == entry["scope"], "fallback_scope_conflict")
                target = fallback_category_id
            require(not restored_routes.get(target, []), "restore_target_redirected")
            if target == fallback_category_id:
                pending_count += 1
                require(pending_count <= max_pending, "pending_capacity")
            data["category_id"] = target
            data = definition("binding", data)
            if current is None:
                # Stable across review/reprepare, without random state or I/O.
                object_id = str(uuid.uuid5(uuid.UUID(cat["space"]),
                                          "structure-binding:" + ":".join(key)))
                require(("binding", object_id) not in cat["objects"], "binding_conflict")
                edits.append({"kind": "binding", "id": object_id,
                              "base_revision": None, "definition": data})
            elif data != current["definition"]:
                edits.append({"kind": "binding", "id": current["id"],
                              "base_revision": current["revision"], "definition": data})
            planned_exact[key] = {"definition": data, "scope": entry["scope"]}
            source_refs.append(ref)
            require(len(edits) <= MAX_EDITS and len(source_refs) <= MAX_REFS, "structure_capacity")

    # Required dependencies are checked against CURRENT entries and bindings.
    for root in source_refs:
        queue, seen = [root], set()
        while queue:
            ref = queue.pop()
            key = ref_key(ref)
            if key in seen:
                continue
            seen.add(key)
            require(len(seen) <= MAX_DEPENDENCIES, "dependency_limit")
            _frozen_entry(state, cat, ref, projects)
            binding = planned_exact.get(key)
            if binding:
                require(binding["scope"]["project"] in projects, "publication_scope_incomplete")
                queue.extend(binding["definition"]["required_refs"])
    return clean_change({"kind": "restore",
        "edits": sorted(edits, key=lambda item: (item["kind"], item["id"])),
        "category_routes": routes, "leaf_routes": [], "restore_from": restore_from,
        "evidence": {"case": "Restore historical category definitions and head-based placement; "
                     "retain current revisions, forks, conditions and dependencies. "
                     f"Placed {len(source_refs)} current heads; {pending_count} in the fallback category.",
                     "source_refs": source_refs, "counterexamples": []}})
