"""Service-generated revision descriptions; no filesystem or identity discovery.

Wall-clock values are observations, never conflict-resolution priorities.
Actor claims are display data. Only the caller bound by Service has authority.
Legacy revisions retain unknown times; no source mtime or model is inferred.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import re

from agent_knowledge.storage.safeio import KBError, canonical

SCHEMA = "knowledge-revision-description/1"
TIME_FIELDS = ("created_at", "updated_at", "content_updated_at", "metadata_updated_at")
AUDIT_FIELDS = {"schema", *TIME_FIELDS, "recorded_at", "created_by", "last_changed_by",
                "actor", "change_kind", "clock_regressed", "history_complete"}
ACTOR_FIELDS = {"actor_id", "client", "model", "role", "identity_source"}


def timestamp(value):
    if type(value) is not str or re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})", value
    ) is None:
        raise KBError("invalid_audit_timestamp")
    if not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise KBError("invalid_audit_timestamp")
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise KBError("invalid_audit_timestamp") from None
    if result.utcoffset() is None:
        raise KBError("invalid_audit_timestamp")
    return result


def _identity(value):
    if value is None:
        return None
    if type(value) is not dict or set(value) - {"client", "model"}:
        raise KBError("invalid_actor_claim")
    for label in value.values():
        if label is not None and (type(label) is not str or not label.strip()
                or len(label) > 120 or any(ord(c) < 32 or ord(c) == 127 for c in label)):
            raise KBError("invalid_actor_claim")
    # Labels must not turn credentials, endpoints or local paths into audit data.
    from agent_knowledge.records.model import public_scan
    if public_scan(value):
        raise KBError("unsafe_actor_label")
    return copy.deepcopy(value)


def actor_for(caller, operation, claim=None, adapter_identity=None):
    claim = _identity(claim)
    adapter = _identity(adapter_identity)
    selected = adapter if adapter is not None else claim
    selected = selected or {}
    source = "adapter_recorded" if adapter is not None else "self_reported"
    if not any(selected.values()):
        source = "unknown"
    return {"actor_id": caller, "client": selected.get("client"), "model": selected.get("model"),
            "role": {"submit": "archive", "revise": "edit", "migrate": "import"}[operation],
            "identity_source": source}


def _validate_actor(value):
    if value is None:
        return
    if type(value) is not dict or set(value) != ACTOR_FIELDS:
        raise KBError("invalid_revision_description")
    if (type(value["actor_id"]) is not str or not value["actor_id"]
            or type(value["role"]) is not str or value["role"] not in {"archive", "edit", "import"}
            or type(value["identity_source"]) is not str
            or value["identity_source"] not in {"adapter_recorded", "self_reported", "unknown"}):
        raise KBError("invalid_revision_description")
    _identity({key: value[key] for key in ("client", "model")})


def validate_audit(value):
    if type(value) is not dict or set(value) != AUDIT_FIELDS or value["schema"] != SCHEMA:
        raise KBError("invalid_revision_description")
    for field in TIME_FIELDS:
        if value[field] is not None:
            timestamp(value[field])
    timestamp(value["recorded_at"])
    for field in ("created_by", "last_changed_by", "actor"):
        _validate_actor(value[field])
    if value["actor"] is None or any(type(value[k]) is not bool for k in ("clock_regressed", "history_complete")):
        raise KBError("invalid_revision_description")
    if (type(value["change_kind"]) is not str
            or value["change_kind"] not in {"created", "imported", "body", "metadata", "body_and_metadata", "merge"}):
        raise KBError("invalid_revision_description")
    return copy.deepcopy(value)


def _common(parents, field):
    values = [parent.get("audit", {}).get(field) for parent in parents]
    return copy.deepcopy(values[0]) if values and all(v == values[0] for v in values) else None


def create_audit(body, meta, parents, actor, now, *, imported=False):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise KBError("invalid_service_clock")
    recorded = now.astimezone(timezone.utc).isoformat()
    for parent in parents:
        if "audit" in parent:
            validate_audit(parent["audit"])
    body_changed = any(parent["body"] != body for parent in parents)
    meta_changed = any(canonical(parent["meta"]) != canonical(meta) for parent in parents)
    if not parents:
        known = not imported
        audit = {"schema": SCHEMA, **{k: recorded if known else None for k in TIME_FIELDS},
                 "created_by": actor if known else None, "last_changed_by": actor if known else None,
                 "change_kind": "created" if known else "imported", "history_complete": known}
    else:
        kind = "body_and_metadata" if body_changed and meta_changed else "body" if body_changed else "metadata" if meta_changed else "merge"
        audit = {"schema": SCHEMA, "created_at": _common(parents, "created_at"),
                 "updated_at": recorded, "content_updated_at": recorded if body_changed else _common(parents, "content_updated_at"),
                 "metadata_updated_at": recorded if meta_changed else _common(parents, "metadata_updated_at"),
                 "created_by": _common(parents, "created_by"), "last_changed_by": actor,
                 "change_kind": kind,
                 "history_complete": all(p.get("audit", {}).get("history_complete", False) for p in parents)}
    audit.update(recorded_at=recorded, actor=copy.deepcopy(actor),
                 clock_regressed=any(now < timestamp(p["audit"]["recorded_at"]) for p in parents if "audit" in p))
    return validate_audit(audit)


def describe_entry(entry):
    audit = validate_audit(entry["audit"]) if "audit" in entry else None
    return {"schema": "knowledge-description-view/1", "id": entry["id"], "revision": entry["revision"],
            "status": "recorded" if audit else "legacy_unknown", "times": {
                field: audit[field] if audit else None for field in TIME_FIELDS},
            "recorded_at": audit["recorded_at"] if audit else None,
            "created_by": audit["created_by"] if audit else None,
            "last_changed_by": audit["last_changed_by"] if audit else None,
            "revision_actor": audit["actor"] if audit else None,
            "change_kind": audit["change_kind"] if audit else None,
            "clock_regressed": audit["clock_regressed"] if audit else None,
            "history_complete": audit["history_complete"] if audit else False,
            "last_verified_at": None}


def display_rows(view):
    """Compact, plain labels for local readers; callers escape their output format."""
    def identity(actor):
        if actor is None:
            return "未记录"
        source = {"self_reported": "调用者声明", "adapter_recorded": "适配器记录", "unknown": "未记录客户端或模型"}[actor["identity_source"]]
        return (actor["client"] or "客户端未记录") + " / " + (actor["model"] or "模型未记录") + "（" + source + "）"
    names = {"created_at": "知识创建时间", "updated_at": "最近更新时间",
             "content_updated_at": "正文更新时间", "metadata_updated_at": "描述信息更新时间"}
    rows = [(names[key], value or "未记录") for key, value in view["times"].items()]
    rows += [("创建者", identity(view["created_by"])), ("最近维护者", identity(view["last_changed_by"])),
             ("修订操作记录者", identity(view["revision_actor"])),
             ("历史记录", "完整记录" if view["history_complete"] else "含未记录历史")]
    if view["clock_regressed"]:
        rows.append(("时间观察", "本次服务时钟早于父修订；顺序以修订关系为准"))
    return rows
