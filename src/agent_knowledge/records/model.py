"""Strict schema and data-only validation; no execution from knowledge text."""
from __future__ import annotations

import copy
import re
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest

CONTRACT_VERSION = 1
SCHEMA_VERSION = 3
KINDS = {"experience", "procedure", "reference", "decision", "project_handoff", "preference", "finding", "learning_state"}
VERIFICATIONS = {"proposed", "observed", "reproduced", "source_backed"}
LIFECYCLES = {"active", "deprecated", "superseded"}


def logical_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", value):
        raise KBError("invalid_logical_name")
    return value


def valid_id(value):
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise KBError("invalid_id") from None
    return value


def request_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", value):
        raise KBError("invalid_request_id")
    return value


def text(value, maximum=10000, required=False):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        raise KBError("invalid_text")
    if required and not value.strip():
        raise KBError("missing_required_text")
    return value


def string_list(value, maximum=100):
    if not isinstance(value, list) or len(value) > maximum:
        raise KBError("invalid_list")
    return [text(v, 500) for v in value]


def normalize_meta(raw, body, *, extension_registry=None):
    if not isinstance(raw, dict):
        raise KBError("invalid_metadata")
    allowed = {"title", "summary", "kind", "topic_id", "project_ids", "tags", "question_aliases",
               "platforms", "component_versions", "preconditions", "tested_scope", "excluded_conditions",
               "verification", "evidence_refs", "verified_scope", "verification_date", "lifecycle",
               "related_ids", "replacement_ids", "aliases", "extensions", "finding", "learning_state",
               "preference", "legacy", "dispute_refs", "source_role", "updated", "updated_at", "required_extensions"}
    if set(raw) - allowed:
        raise KBError("unknown_metadata_field")
    meta = copy.deepcopy(raw)
    from agent_knowledge.records.metadata_extensions import ExtensionRegistry
    registry = extension_registry or ExtensionRegistry()
    extensions = registry.validate(meta.get("extensions", {}), required=meta.get("required_extensions", []))
    if "extensions" in meta:
        meta["extensions"] = extensions
    text(body, 500000, required=True)
    text(meta.get("title"), 500, True); text(meta.get("summary"), 2000, True)
    meta.setdefault("kind", "experience")
    meta.setdefault("topic_id", "inbox")
    topic = meta["topic_id"]
    if not isinstance(topic, str) or len(topic.split("/")) > 8:
        raise KBError("invalid_topic")
    for part in topic.split("/"):
        logical_name(part)
    if meta["kind"] not in KINDS:
        raise KBError("invalid_kind")
    meta.setdefault("verification", "proposed")
    meta.setdefault("lifecycle", "active")
    if meta["verification"] not in VERIFICATIONS or meta["lifecycle"] not in LIFECYCLES:
        raise KBError("invalid_state")
    for name in ("project_ids", "tags", "question_aliases", "platforms", "related_ids", "replacement_ids", "aliases", "dispute_refs"):
        meta[name] = string_list(meta.get(name, []))
    for name in ("related_ids", "replacement_ids"):
        for value in meta[name]:
            valid_id(value)
    for name in ("preconditions", "excluded_conditions"):
        rules = meta.setdefault(name, [])
        if not isinstance(rules, list) or len(rules) > 100:
            raise KBError("invalid_conditions")
        for rule in rules:
            if not isinstance(rule, dict) or not isinstance(rule.get("field"), str) or not isinstance(rule.get("op"), str):
                raise KBError("invalid_condition")
            if set(rule) - {"field", "op", "value", "required", "description"}:
                raise KBError("invalid_condition")
    evidence = meta.setdefault("evidence_refs", [])
    if not isinstance(evidence, list) or len(evidence) > 100:
        raise KBError("invalid_evidence")
    for row in evidence:
        if not isinstance(row, dict):
            raise KBError("invalid_evidence")
        text(row.get("id"), 200, True); text(row.get("source_id"), 200, True)
        text(row.get("summary"), 5000, True)
        if row.get("required", False) and not row.get("available", True):
            meta.setdefault("extensions", {})["required_evidence_missing"] = True
    if meta["verification"] != "proposed" and not evidence:
        raise KBError("evidence_required")
    if meta["verification"] == "reproduced" and len({x["source_id"] for x in evidence}) < 2:
        raise KBError("independent_evidence_required")
    if meta["kind"] == "finding":
        finding = meta.setdefault("finding", {})
        if not isinstance(finding, dict) or set(finding) - {"observed", "candidate_cause", "causal_evidence", "fix_result", "counterexamples"}:
            raise KBError("invalid_finding")
    if meta["kind"] == "learning_state":
        learning = meta.setdefault("learning_state", {})
        if not isinstance(learning, dict) or set(learning) - {"discussed", "self_report", "exercise_evidence", "open_questions"}:
            raise KBError("invalid_learning_state")
    if len(canonical(meta)) > 250000:
        raise KBError("size_limit")
    return meta


def public_scan(value):
    """Conservative publication lint, not a substitute for source permission/review."""
    value = canonical(value).decode("utf-8")
    rules = {
        "credential_pattern": r"(?i)(?:gh[pousr]_[A-Za-z0-9]{12,}|github_pat_|-----BEGIN .*PRIVATE KEY|Bearer\s+\S+|(?:password|secret|token)\s*[:=]\s*[^\s,}]{6,})",
        "absolute_path": r"(?:(?<![A-Za-z])[A-Za-z]:[/\\]|/(?:root|home|mnt|etc|Users)/)",
        "numeric_endpoint": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        "synthetic_secret": r"SYNTHETIC_SECRET_[A-Za-z0-9]+",
    }
    return [name for name, pattern in rules.items() if re.search(pattern, value)]


def revision_for(entry):
    return digest(canonical({k: v for k, v in entry.items() if k != "revision"}))
