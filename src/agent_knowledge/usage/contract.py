"""Local usage v2: bounded data contracts, not authority supplied by a client."""
from __future__ import annotations

import json
import re
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest

SCHEMA = "knowledge-usage-event/2"
MAX_BYTES = 32768
ADOPTION = {"task_id", "knowledge_id", "knowledge_revision", "delivery_receipt_id", "navigation_id"}
FIELDS = {
    "task": {"task_id", "window_id", "data_kind", "retrieval_requested"},
    "search": {"task_id", "request_fingerprint", "match_status", "coverage_status", "generation",
               "index_generation", "control_checkpoint", "scope_revision"},
    "delivery": {"task_id", "knowledge_id", "knowledge_revision", "mode", "navigation_id",
                 "navigation", "classification", "control_checkpoint", "scope_revision"},
    "adoption": ADOPTION,
    "assessment": {"task_id", "delivery_receipt_id", "assessment", "reason", "agent_outcome"},
    "retraction": {"target_event_id"},
    "correction": {"target_event_id", "replacement"},
    "resolution": {"root_event_id", "candidates", "selection", "supersedes"},
    "outcome": {"task_id", "adoption_event_id", "knowledge_id", "knowledge_revision", "evidence_id",
                "evidence_kind", "outcome", "independent_observation_id"},
}


def require(ok, code="invalid_usage"):
    if not ok:
        raise KBError(code)


def identifier(value):
    require(type(value) is str, "invalid_id")
    try:
        require(str(uuid.UUID(value)) == value, "invalid_id")
    except (ValueError, AttributeError):
        raise KBError("invalid_id") from None
    return value


def sha(value):
    require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None,
            "invalid_digest")
    return value


def optional_id(value):
    if value is not None:
        identifier(value)


def shape(value, fields):
    require(type(value) is dict and set(value) == fields, "invalid_fields")


def enum(value, choices):
    require(type(value) is str and value in choices, "invalid_enum")


def ids(values):
    require(type(values) is list and len(values) <= 64, "invalid_refs")
    for value in values:
        identifier(value)
    require(values == sorted(set(values)), "invalid_refs")


def adoption(value):
    shape(value, ADOPTION)
    identifier(value["task_id"])
    identifier(value["knowledge_id"])
    sha(value["knowledge_revision"])
    optional_id(value["delivery_receipt_id"])
    optional_id(value["navigation_id"])
    require(value["navigation_id"] is None or value["delivery_receipt_id"] is not None)


def payload(kind, value):
    require(type(kind) is str and kind in FIELDS, "invalid_kind")
    shape(value, FIELDS[kind])
    if "task_id" in value:
        identifier(value["task_id"])
    if kind == "task":
        identifier(value["window_id"])
        enum(value["data_kind"], {"synthetic", "real_observation"})
        require(type(value["retrieval_requested"]) is bool)
    elif kind == "search":
        for key in ("request_fingerprint", "generation", "index_generation", "control_checkpoint"):
            sha(value[key])
        enum(value["match_status"], {"found", "weak_match", "no_match"})
        enum(value["coverage_status"], {"complete", "incomplete"})
    elif kind == "delivery":
        identifier(value["knowledge_id"])
        sha(value["knowledge_revision"])
        sha(value["control_checkpoint"])
        enum(value["mode"], {"direct", "cache", "navigation", "unknown"})
        optional_id(value["navigation_id"])
        if value["mode"] == "navigation":
            identifier(value["navigation_id"])
            nav = value["navigation"]
            shape(nav, {"tree_version", "scope_revision", "nodes"})
            sha(nav["tree_version"])
            require(nav["scope_revision"] == value["scope_revision"], "scope_mismatch")
            require(type(nav["nodes"]) is list and 1 <= len(nav["nodes"]) <= 32)
            for node in nav["nodes"]:
                identifier(node)
            require(len(set(nav["nodes"])) == len(nav["nodes"]), "invalid_navigation")
        else:
            require(value["navigation_id"] is None and value["navigation"] is None,
                    "invalid_navigation")
        shape(value["classification"], {"ref", "version"})
        sha(value["classification"]["ref"])
        sha(value["classification"]["version"])
    elif kind == "adoption":
        adoption(value)
    elif kind == "assessment":
        optional_id(value["delivery_receipt_id"])
        enum(value["assessment"], {"not_used", "unknown"})
        enum(value["reason"], {"not_applicable", "duplicate", "already_known", "uncertain"})
        enum(value["agent_outcome"], {"unobserved", "succeeded", "failed", "inconclusive"})
    elif kind == "retraction":
        identifier(value["target_event_id"])
    elif kind == "correction":
        identifier(value["target_event_id"])
        adoption(value["replacement"])
    elif kind == "resolution":
        identifier(value["root_event_id"])
        ids(value["candidates"])
        ids(value["supersedes"])
        optional_id(value["selection"])
        require(value["selection"] is None or value["selection"] in value["candidates"])
    elif kind == "outcome":
        identifier(value["evidence_id"])
        optional_id(value["adoption_event_id"])
        optional_id(value["independent_observation_id"])
        enum(value["evidence_kind"], {"tool_receipt", "human_feedback"})
        enum(value["outcome"], {"succeeded", "failed", "inconclusive"})
        if value["adoption_event_id"] is None:
            require(value["knowledge_id"] is None and value["knowledge_revision"] is None)
        else:
            identifier(value["knowledge_id"])
            sha(value["knowledge_revision"])
        if value["evidence_kind"] == "human_feedback":
            require(value["independent_observation_id"] is None)
    if "scope_revision" in value:
        if value["scope_revision"] != "initial":
            sha(value["scope_revision"])
    require(len(canonical(value)) <= MAX_BYTES, "size_limit")
    return json.loads(canonical(value))


def event(kind, event_id, node_id, actor_id, value):
    for item in (event_id, node_id, actor_id):
        identifier(item)
    body = {"schema": SCHEMA, "event_id": event_id, "node_id": node_id,
            "actor_id": actor_id, "kind": kind, "payload": payload(kind, value)}
    if kind == "task":
        require(event_id == value["task_id"], "identity_mismatch")
    return dict(body, content_sha256=digest(canonical(body)))


def validate_event(value):
    shape(value, {"schema", "event_id", "node_id", "actor_id", "kind", "payload", "content_sha256"})
    require(value["schema"] == SCHEMA, "schema_version")
    expected = event(value["kind"], value["event_id"], value["node_id"], value["actor_id"], value["payload"])
    require(canonical(expected) == canonical(value), "integrity_error")
    return expected
