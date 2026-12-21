"""Pure, shared replay of reviewed structural activations; never performs I/O."""
from __future__ import annotations

import copy

from agent_knowledge.catalog.contract import (MAX_HISTORY, MAX_OBJECTS, definition, ref_key, scope)
from agent_knowledge.records.metadata_audit import timestamp, validate_audit
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.usage.contract import identifier, require, sha


def validate_maintenance(raw):
    from agent_knowledge.structure.contract import SCHEMA, clean_change
    require(type(raw) is dict and set(raw) == {
        "schema", "change", "records", "recorded_at", "reason"}, "structure_integrity")
    require(raw["schema"] == SCHEMA, "unsupported_structure")
    clean = clean_change(raw["change"])
    require(clean == raw["change"], "structure_integrity")
    timestamp(raw["recorded_at"])
    require(type(raw["reason"]) is str and 0 < len(raw["reason"].strip()) <= 4000,
            "structure_integrity")
    records = raw["records"]
    require(type(records) is list and len(records) <= 384, "structure_capacity")
    seen = set()
    for row in records:
        fields = {"schema", "kind", "id", "stage", "definition", "scope", "parent_revision",
                  "audit", "change_count", "aliases", "revision"}
        require(type(row) is dict and row.get("kind") in {"category", "binding", "view"},
                "structure_integrity")
        if row["kind"] in {"category", "view"}:
            fields.add("structure_updated_at")
            timestamp(row["structure_updated_at"])
        require(set(row) == fields and row["schema"] == "candidate-catalog/1" and
                row["stage"] == "candidate", "structure_integrity")
        identifier(row["id"])
        if row["parent_revision"] is not None:
            sha(row["parent_revision"])
        definition(row["kind"], row["definition"])
        scope(row["scope"])
        validate_audit(row["audit"])
        require(row["audit"]["recorded_at"] == raw["recorded_at"] and
                type(row["change_count"]) is int and row["change_count"] >= 0,
                "structure_integrity")
        require(type(row["aliases"]) is list and all(type(a) is str for a in row["aliases"])
                and row["aliases"] == sorted(set(row["aliases"])), "structure_integrity")
        require(row["revision"] == digest(canonical({k: v for k, v in row.items() if k != "revision"})),
                "structure_integrity")
        key = row["kind"], row["id"]
        require(key not in seen, "structure_integrity")
        seen.add(key)
    require(len(canonical(raw)) <= 1048576, "structure_capacity")
    return copy.deepcopy(raw)


def maintenance_from_event(event):
    """All consumers validate the same activated payload and complete digest."""
    if "maintenance" not in event:
        return None
    fields = {"type", "schema", "operation_id", "proposal_id", "review_id", "packet_digest",
              "source_generation", "scope_projects", "publication_revision", "fingerprint", "maintenance"}
    require(set(event) - {"_objects"} == fields and event["type"] == "publication_activate"
            and event["schema"] == "reviewed-publication/1", "structure_integrity")
    for field in ("operation_id", "proposal_id", "review_id"):
        identifier(event[field])
    for field in ("packet_digest", "source_generation", "publication_revision", "fingerprint"):
        sha(event[field])
    require(event["publication_revision"] == digest(canonical({k: v for k, v in event.items()
            if k not in {"publication_revision", "_objects"}})), "structure_integrity")
    bundle = validate_maintenance(event["maintenance"])
    require(all(row["scope"]["project"] in event["scope_projects"] for row in bundle["records"]),
            "structure_integrity")
    return bundle


def project_catalog(cat, bundle, checkpoint, proposal_id):
    """Validate all parent revisions before exposing a new detached catalog."""
    bundle = validate_maintenance(bundle)
    result = copy.deepcopy(cat)
    for row in bundle["records"]:
        key = row["kind"], row["id"]
        old = result["objects"].get(key)
        require(row["parent_revision"] == (old["revision"] if old else None), "structure_integrity")
        require(row["change_count"] == (old["change_count"] + 1 if old else 0), "structure_integrity")
        if old:
            require(row["scope"] == old["scope"] and set(old["aliases"]) <= set(row["aliases"]),
                    "structure_integrity")
            if row["kind"] == "binding":
                require(all(row["definition"][k] == old["definition"][k]
                            for k in old["definition"] if k != "category_id"), "structure_integrity")
        result["objects"][key] = copy.deepcopy(row)
        result["history"][(*key, row["revision"])] = copy.deepcopy(row)
    require(len(result["objects"]) <= MAX_OBJECTS and len(result["history"]) <= MAX_HISTORY,
            "catalog_capacity")
    routes = result.setdefault("category_routes", {})
    for route in bundle["change"]["category_routes"]:
        source = result["objects"].get(("category", route["source"]))
        require(source is not None, "structure_integrity")
        for target in route["targets"]:
            row = result["objects"].get(("category", target))
            require(row is not None and row["scope"] == source["scope"], "structure_integrity")
        routes[route["source"]] = {"targets": list(route["targets"]), "reason": bundle["reason"],
                                   "proposal_id": proposal_id}
    result["generation"] = checkpoint
    return result


def project_state(state, bundle, checkpoint, proposal_id):
    """Append-only leaf routing effects; no body, index, policy or head changes."""
    bundle = validate_maintenance(bundle)
    result = dict(state, routes=copy.deepcopy(state["routes"]), control=copy.deepcopy(state["control"]))
    for route in bundle["change"]["leaf_routes"]:
        source = route["source"]
        key = source["id"], source["revision"]
        original = result["entries"].get(key)
        require(original is not None and source["id"] not in result["routes"], "structure_integrity")
        targets = []
        for ref in route["targets"]:
            target = result["entries"].get((ref["id"], ref["revision"]))
            require(target is not None and target["scope"] == original["scope"], "structure_integrity")
            targets.append({"id": ref["id"], "revision": ref["revision"]})
        result["routes"][source["id"]] = {"kind": bundle["change"]["kind"], "targets": targets,
            "source_revision": source["revision"], "reason": bundle["reason"], "proposal_id": proposal_id}
        # A structural redirect applies to this revision only. It must not
        # invent an entity-wide lifecycle decision or invalidate its evidence.
    if bundle["change"]["leaf_routes"]:
        result["control_checkpoint"] = checkpoint
    return result


def routed_revision(state, entry_id, revision):
    route = state["routes"].get(entry_id)
    return route is not None and route["source_revision"] == revision
