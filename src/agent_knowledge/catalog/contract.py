"""Versioned, data-only contracts for local candidate organization (stage 3A)."""
from __future__ import annotations

import copy
import re

from agent_knowledge.records.metadata_extensions import ExtensionRegistry
from agent_knowledge.records.model import KINDS, logical_name, valid_id, text
from agent_knowledge.storage.safeio import KBError, canonical

SCHEMA = "candidate-catalog/1"
KINDS_CATALOG = {"project", "category", "mapping", "view", "binding"}
MAX_OBJECTS = 2048
MAX_HISTORY = 8192
MAX_DEPTH = 32
MAX_DEPENDENCIES = 257  # root plus the 256 permitted direct references


def require(ok, code="invalid_catalog"):
    if not ok:
        raise KBError(code)


def plain(value):
    # Check exact JSON types/depth/size before copying caller-controlled objects.
    ExtensionRegistry().validate({"catalog.payload.v1": value})
    return copy.deepcopy(value)


def sha(value):
    require(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def reference(raw):
    require(type(raw) is dict and set(raw) == {"knowledge_space", "id", "revision"})
    return {"knowledge_space": valid_id(raw["knowledge_space"]),
            "id": valid_id(raw["id"]), "revision": sha(raw["revision"])}


def ref_key(raw):
    ref = reference(raw)
    return ref["knowledge_space"], ref["id"], ref["revision"]


def deduplicate_refs(refs):
    require(type(refs) is list and len(refs) <= 256)
    keys = sorted({ref_key(ref) for ref in refs})
    return [dict(zip(("knowledge_space", "id", "revision"), key)) for key in keys]


def _strings(values):
    require(type(values) is list and len(values) <= 64)
    for value in values:
        text(value, 500, True)
    require(len(values) == len(set(values)))


def _ids(values, nullable=False):
    if nullable and values is None:
        return
    require(type(values) is list and len(values) <= 64 and (not nullable or bool(values)))
    for value in values:
        valid_id(value)
    require(len(values) == len(set(values)))


def scope(raw):
    require(type(raw) is dict and set(raw) == {"space", "project", "visibility"})
    logical_name(raw["space"])
    logical_name(raw["project"])
    # Publication is a separate stage. Candidate scope cannot grant sharing.
    require(raw["visibility"] == "private", "candidate_scope_required")
    return copy.deepcopy(raw)


def definition(kind, raw):
    require(type(kind) is str and kind in KINDS_CATALOG)
    raw = plain(raw)
    common = {"title", "summary", "aliases"}
    fields = {
        "project": common,
        "category": common | {"parent_id", "includes", "excludes"},
        "view": common | {"selector"},
        "mapping": {"node_id", "local_alias", "project_id"},
        "binding": {"ref", "category_id", "project_ids", "source_project_ids", "applicability", "required_refs"},
    }
    require(type(raw) is dict and set(raw) == fields[kind])
    if kind in {"project", "category", "view"}:
        text(raw["title"], 500, True)
        text(raw["summary"], 2000, True)
        _strings(raw["aliases"])
    if kind == "category":
        if raw["parent_id"] is not None:
            valid_id(raw["parent_id"])
        _strings(raw["includes"])
        _strings(raw["excludes"])
    if kind == "mapping":
        logical_name(raw["node_id"])
        logical_name(raw["local_alias"])
        valid_id(raw["project_id"])
    if kind == "view":
        selector = raw["selector"]
        require(type(selector) is dict and set(selector) == {"category_id", "project_id", "kind", "task_type"})
        for field in ("category_id", "project_id"):
            if selector[field] is not None:
                valid_id(selector[field])
        require(selector["kind"] is None or (type(selector["kind"]) is str and selector["kind"] in KINDS))
        if selector["task_type"] is not None:
            logical_name(selector["task_type"])
    if kind == "binding":
        raw["ref"] = reference(raw["ref"])
        if raw["category_id"] is not None:
            valid_id(raw["category_id"])
        for field in ("project_ids", "source_project_ids"):
            _ids(raw[field])
        app = raw["applicability"]
        require(type(app) is dict and set(app) == {"project_ids", "task_types"})
        _ids(app["project_ids"], nullable=True)
        if app["task_types"] is not None:
            _strings(app["task_types"])
            require(bool(app["task_types"]))
            for item in app["task_types"]:
                logical_name(item)
        raw["required_refs"] = deduplicate_refs(raw["required_refs"])
    require(len(canonical(raw)) <= 100000, "size_limit")
    return raw


def object_links(kind, data):
    """Only semantic object references, never paths or executable selectors."""
    links = []
    if kind == "category" and data["parent_id"]:
        links.append(("category", data["parent_id"]))
    elif kind == "mapping":
        links.append(("project", data["project_id"]))
    elif kind == "view":
        for field, target in (("category_id", "category"), ("project_id", "project")):
            if data["selector"][field]:
                links.append((target, data["selector"][field]))
    elif kind == "binding":
        if data["category_id"]:
            links.append(("category", data["category_id"]))
        links.extend(("project", item) for item in data["project_ids"] + data["source_project_ids"]
                     + (data["applicability"]["project_ids"] or []))
    return links
