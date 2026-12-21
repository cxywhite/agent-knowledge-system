"""Read-only organization metadata and authorized catalog projection.

validate(value) returns a fresh organization_v1 dictionary or raises ValueError.
Logical labels use the core's [a-z][a-z0-9-]{0,63} syntax. Dates use YYYY-MM-DD;
timestamps use ISO calendar date/time with seconds and an explicit offset (Z
means +00:00). Organized-day filtering uses the timestamp's recorded offset.

browse calls authorized_entries exactly once and preserves each returned head
revision and its control overlay. Counts describe these authorized revisions,
before truncation; missing counts describe all authorized revisions before
filtering. A legacy projection has schema=None and organized_at=None and is
not itself a valid organization_v1 record. Invalid present metadata fails
validation rather than silently becoming legacy. No file I/O occurs here.
"""
from __future__ import annotations

import copy
from datetime import date, datetime
import re

SCHEMA = "knowledge-organization/1"
_FIELDS = frozenset({
    "schema", "origin_node_id", "recording_node_id", "source_project_ids",
    "event_date", "event_date_basis", "organized_at", "validity_inferred",
})
_DIMENSIONS = (
    "origin_node_id", "recording_node_id", "source_project_ids",
    "event_date", "organized_at",
)


def _logical(value, field):
    if type(value) is not str or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", value) is None:
        raise ValueError("invalid " + field)
    return value


def _projects(value):
    if type(value) is not list:
        raise ValueError("invalid source_project_ids")
    return [_logical(item, "source_project_ids") for item in value]


def _date(value, field):
    if type(value) is not str or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("invalid " + field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid " + field) from None


def _timestamp(value):
    if type(value) is not str or re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})", value
    ) is None:
        raise ValueError("invalid organized_at")
    if not value.endswith("Z") and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError("invalid organized_at")
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid organized_at") from None
    if result.utcoffset() is None:
        raise ValueError("invalid organized_at")
    return result


def validate(value):
    """Validate the exact metadata contract without coercion or inference."""
    if type(value) is not dict or value.keys() != _FIELDS:
        raise ValueError("invalid organization fields")
    if value["schema"] != SCHEMA:
        raise ValueError("invalid organization schema")
    for field in ("origin_node_id", "recording_node_id"):
        if value[field] is not None:
            _logical(value[field], field)
    projects = _projects(value["source_project_ids"])
    if value["event_date"] is not None:
        _date(value["event_date"], "event_date")
    basis = value["event_date_basis"]
    if type(basis) is not str or basis not in {"task_record", "source_text", "unknown"}:
        raise ValueError("invalid event_date_basis")
    if value["event_date"] is None and basis != "unknown":
        raise ValueError("unknown event_date requires unknown basis")
    _timestamp(value["organized_at"])
    if value["validity_inferred"] is not False:
        raise ValueError("validity_inferred must be False")
    result = dict(value)
    result["source_project_ids"] = projects
    return result


def _organization(meta):
    extensions = meta.get("extensions", {})
    if type(extensions) is not dict:
        raise ValueError("invalid extensions")
    if "organization_v1" in extensions:
        return validate(extensions["organization_v1"]), "organization_v1"
    return {
        "schema": None,
        "origin_node_id": None,
        "recording_node_id": None,
        "source_project_ids": _projects(extensions.get("source_project_ids", [])),
        "event_date": None,
        "event_date_basis": "unknown",
        "organized_at": None,
        "validity_inferred": False,
    }, "legacy"


def _validate_query(*, origin_node=None, recording_node=None, project=None,
                    since=None, until=None, time_field="event", limit=100):
    for field, value in (("origin_node", origin_node), ("recording_node", recording_node),
                         ("project", project)):
        if value is not None:
            _logical(value, field)
    if type(time_field) is not str or time_field not in {"event", "organized"}:
        raise ValueError("time_field must be event or organized")
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("limit must be an integer from 1 to 200")
    lower = _date(since, "since") if since is not None else None
    upper = _date(until, "until") if until is not None else None
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("since must not follow until")
    return lower, upper


def browse(service, *, origin_node=None, recording_node=None, project=None,
           since=None, until=None, time_field="event", limit=100):
    """Return metadata only, applying exact AND predicates to authorized heads.

    observed_* lists include all authorized entries, even those filtered out.
    Empty authorized snapshots have empty observed lists: this API supplies no
    snapshot header when it returns no entries. Permissions/errors propagate.
    No other Service methods, evidence, source text, or storage paths are used.
    """
    lower, upper = _validate_query(
        origin_node=origin_node, recording_node=recording_node, project=project,
        since=since, until=until, time_field=time_field, limit=limit,
    )
    entries = service.authorized_entries()
    matched = []
    missing_counts = dict.fromkeys(_DIMENSIONS, 0)
    missing_metadata_count = 0
    unknown_date_count = 0
    date_excluded_unknown_count = 0
    observed = {key: set() for key in ("generation", "control_checkpoint", "scope_revision")}
    for entry in entries:
        for key in observed:
            if entry.get(key) is not None:
                observed[key].add(entry[key])
        organization, status = _organization(entry["meta"])
        missing_metadata_count += status == "legacy"
        for key in missing_counts:
            missing_counts[key] += organization[key] is None or organization[key] == []
        selected = organization["event_date" if time_field == "event" else "organized_at"]
        day = None if selected is None else (
            _date(selected, "event_date") if time_field == "event" else _timestamp(selected).date()
        )
        unknown_date_count += day is None
        if origin_node is not None and organization["origin_node_id"] != origin_node:
            continue
        if recording_node is not None and organization["recording_node_id"] != recording_node:
            continue
        if project is not None and project not in organization["source_project_ids"]:
            continue
        if lower is not None or upper is not None:
            if day is None:
                date_excluded_unknown_count += 1
                continue
            if (lower is not None and day < lower) or (upper is not None and day > upper):
                continue
        matched.append({
            "id": entry["id"],
            "revision": entry["revision"],
            "title": entry["meta"]["title"],
            "topic": entry["meta"]["topic_id"],
            "organization": organization,
            "metadata_status": status,
            "control": copy.deepcopy(entry["control"]),
            "generation": entry["generation"],
            "control_checkpoint": entry["control_checkpoint"],
            "scope_revision": entry["scope_revision"],
        })
    matched.sort(key=lambda row: (row["id"], row["revision"]))
    returned = matched[:limit]
    return {
        "schema": "knowledge-organization-browse/1",
        "matches": returned,
        "total_matches": len(matched),
        "returned_count": len(returned),
        "truncated": len(matched) > len(returned),
        "limit": limit,
        "authorized_entry_count": len(entries),
        "missing_metadata_count": missing_metadata_count,
        "missing_counts": missing_counts,
        "unknown_date_count": unknown_date_count,
        "date_excluded_unknown_count": date_excluded_unknown_count,
        "count_unit": "authorized_head_revision",
        "missing_count_scope": "all_authorized_entries_before_filters",
        "result_scope": "current_authorized_entries_only",
        "absence_statement": "No matches refers only to this authorized view and these filters.",
        "time_field": time_field,
        "date_semantics": "calendar_date_in_recorded_offset",
        "observed_generations": sorted(observed["generation"]),
        "observed_control_checkpoints": sorted(observed["control_checkpoint"]),
        "observed_scope_revisions": sorted(observed["scope_revision"]),
    }
