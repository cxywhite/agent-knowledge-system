"""Bounded, data-only suggestions for independently reviewed structure changes."""
from __future__ import annotations

from agent_knowledge.catalog.contract import definition, plain, reference, ref_key, require, scope, sha
from agent_knowledge.records.model import text, valid_id

SCHEMA = "reviewed-structure/1"
KINDS = frozenset({"bootstrap", "relocate", "category_split", "category_merge",
                   "leaf_split", "leaf_merge", "deduplicate", "restore", "generalize"})
MAX_EDITS = 128
MAX_ROUTES = 32
MAX_TARGETS = 32
MAX_REFS = 256


def _refs(raw, maximum=MAX_REFS):
    require(type(raw) is list and len(raw) <= maximum, "invalid_structure")
    refs = [reference(item) for item in raw]
    require(len({ref_key(item) for item in refs}) == len(refs), "duplicate_structure_ref")
    return refs


def _edit(raw):
    fields = {"kind", "id", "base_revision", "definition"}
    require(type(raw) is dict and fields <= raw.keys()
            and not raw.keys() - (fields | {"scope"}), "invalid_structure_edit")
    kind = raw["kind"]
    require(type(kind) is str and kind in {"category", "binding", "view"},
            "invalid_structure_edit")
    valid_id(raw["id"])
    base = raw["base_revision"]
    if base is not None:
        sha(base)
    require("scope" not in raw or (base is None and kind != "binding"),
            "scope_change_requires_maintenance")
    require(base is not None or kind == "binding" or "scope" in raw, "scope_required")
    # Catalog normalizes required_refs; reject duplicates before that normalization.
    if kind == "binding":
        require(type(raw["definition"]) is dict, "invalid_structure_edit")
        _refs(raw["definition"].get("required_refs"))
    result = {"kind": kind, "id": raw["id"], "base_revision": base,
              "definition": definition(kind, raw["definition"])}
    if "scope" in raw:
        result["scope"] = scope(raw["scope"])
    return result


def _routes(raw, *, leaf=False):
    require(type(raw) is list and len(raw) <= MAX_ROUTES, "invalid_structure_routes")
    result, sources = [], set()
    for route in raw:
        require(type(route) is dict and set(route) == {"source", "targets"},
                "invalid_structure_routes")
        targets = route["targets"]
        require(type(targets) is list and len(targets) <= MAX_TARGETS,
                "invalid_structure_routes")
        if leaf:
            source = reference(route["source"])
            source_key = ref_key(source)
            targets = _refs(targets, MAX_TARGETS)
            target_keys = [ref_key(item) for item in targets]
            require(bool(targets), "invalid_structure_routes")
        else:
            source = source_key = valid_id(route["source"])
            target_keys = targets = [valid_id(item) for item in targets]
        require(source_key not in sources and source_key not in target_keys
                and len(set(target_keys)) == len(target_keys), "duplicate_structure_route")
        sources.add(source_key)
        result.append({"source": source, "targets": targets})
    return result


def clean_change(raw):
    """Return detached exact JSON; the outer publication owns schema and authority.

    The shared plain-data guard bounds the complete request to 250,000 bytes
    and depth 16 before copying. Empty category targets deactivate an old route;
    leaf routes always retain at least one exact destination.
    """
    raw = plain(raw)
    require(type(raw) is dict and set(raw) == {
        "kind", "edits", "category_routes", "leaf_routes", "restore_from", "evidence"},
        "invalid_structure")
    require(type(raw["kind"]) is str and raw["kind"] in KINDS, "invalid_structure")
    require(type(raw["edits"]) is list and len(raw["edits"]) <= MAX_EDITS,
            "structure_capacity")
    edits = [_edit(item) for item in raw["edits"]]
    require(len({(item["kind"], item["id"]) for item in edits}) == len(edits),
            "duplicate_structure_edit")
    categories = _routes(raw["category_routes"])
    leaves = _routes(raw["leaf_routes"], leaf=True)
    if raw["kind"] == "restore":
        sha(raw["restore_from"])
        require(not leaves, "restore_leaf_routes_immutable")
    else:
        require(raw["restore_from"] is None, "invalid_structure_restore")
    evidence = raw["evidence"]
    require(type(evidence) is dict and set(evidence) == {
        "case", "source_refs", "counterexamples"}, "invalid_structure_evidence")
    text(evidence["case"], 2000, True)
    return {"kind": raw["kind"], "edits": edits, "category_routes": categories,
            "leaf_routes": leaves, "restore_from": raw["restore_from"],
            "evidence": {"case": evidence["case"],
                         "source_refs": _refs(evidence["source_refs"]),
                         "counterexamples": _refs(evidence["counterexamples"])}}
