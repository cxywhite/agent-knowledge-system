"""Exact data contracts for local adaptive observation; no I/O or authority."""
from __future__ import annotations

from dataclasses import dataclass

from agent_knowledge.records.model import logical_name
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.usage.contract import enum, identifier, require, sha, shape

SCHEMA = "adaptive-index-shadow/1"
MAX_ROWS = 2000
WINDOW_SIZE = 20
MIN_COMPLETE = 18
BASELINE_WINDOWS = 3
FEEDBACK = ("absent", "not_used", "adopted", "unknown", "conflicted")
SNAPSHOT_FIELDS = {"scope", "rows", "knowledge_generation", "control_checkpoint",
                   "authorization_revision", "source_revision"}


def rule(value=None):
    """Only these three knobs are calibratable; revision = SHA256(canonical(rule))."""
    if value is None:
        value = {"schema": SCHEMA, "cost_ratio_milli": 1500,
                 "consecutive_windows": 2, "cooldown_windows": 3}
    shape(value, {"schema", "cost_ratio_milli", "consecutive_windows", "cooldown_windows"})
    require(type(value["schema"]) is str and value["schema"] == SCHEMA, "invalid_adaptive_rule")
    for field, low, high in (("cost_ratio_milli", 1300, 2000),
                             ("consecutive_windows", 2, 3), ("cooldown_windows", 3, 6)):
        require(type(value[field]) is int and low <= value[field] <= high, "invalid_adaptive_rule")
    return dict(value)


def rule_revision(value=None):
    return digest(canonical(rule(value)))


def scope(value):
    shape(value, {"node_id", "knowledge_space", "category_id", "category_revision", "project_id",
                  "task_type", "model_binding", "measurement_version", "cost_unit", "data_kind"})
    for field in ("node_id", "knowledge_space", "category_id"):
        identifier(value[field])
    sha(value["category_revision"])
    if value["project_id"] is not None:
        identifier(value["project_id"])
    for field in ("task_type", "model_binding", "measurement_version"):
        require(type(value[field]) is str, "invalid_adaptive_scope")
        logical_name(value[field])
    enum(value["cost_unit"], {"characters", "tokens"})
    enum(value["data_kind"], {"real_observation", "synthetic"})
    if value["cost_unit"] == "tokens":
        measurement = value["measurement_version"]
        require(measurement not in {"unknown", "unspecified", "none", "tokens", "estimated"}
                and not any(part in {"char", "chars", "character", "characters"}
                            for part in measurement.split("-")), "token_measurement_required")
    # The trusted observation adapter proves which measurer actually ran.
    return dict(value)


def scope_id(value):
    return digest(canonical(scope(value)))


@dataclass(frozen=True)
class ObservationSnapshot:
    scope: dict
    rows: tuple
    knowledge_generation: str
    control_checkpoint: str
    authorization_revision: str
    source_revision: str


def _rows(values):
    require(type(values) is list and len(values) <= MAX_ROWS, "invalid_observation_rows")
    rows, tasks, sequences = [], set(), set()
    for row in values:
        shape(row, {"task_id", "sequence", "complete", "reading_cost", "fallback", "feedback"})
        identifier(row["task_id"])
        require(type(row["sequence"]) is int and 1 <= row["sequence"] <= MAX_ROWS,
                "invalid_observation_sequence")
        require(type(row["complete"]) is bool, "invalid_observation_complete")
        require(row["reading_cost"] is None or
                (type(row["reading_cost"]) is int and row["reading_cost"] >= 0), "invalid_reading_cost")
        require(row["fallback"] is None or type(row["fallback"]) is bool, "invalid_fallback")
        require(not row["complete"] or (row["reading_cost"] is not None and row["fallback"] is not None),
                "incomplete_observation")
        enum(row["feedback"], FEEDBACK)
        require(row["task_id"] not in tasks and row["sequence"] not in sequences,
                "duplicate_observation")
        tasks.add(row["task_id"])
        sequences.add(row["sequence"])
        rows.append(dict(row))
    require(sequences == set(range(1, len(rows) + 1)), "invalid_observation_sequence")
    return sorted(rows, key=lambda row: row["sequence"])


def snapshot_dict(value):
    """Validate the detached JSON form used by project; no original data retained."""
    shape(value, SNAPSHOT_FIELDS)
    checked_scope = scope(value["scope"])
    for field in SNAPSHOT_FIELDS - {"scope", "rows"}:
        sha(value[field])
    return {"scope": checked_scope, "rows": _rows(value["rows"]),
            **{field: value[field] for field in sorted(SNAPSHOT_FIELDS - {"scope", "rows"})}}


def snapshot(value):
    require(type(value) is ObservationSnapshot, "untrusted_observation_snapshot")
    require(type(value.rows) is tuple and len(value.rows) <= MAX_ROWS, "invalid_observation_rows")
    return snapshot_dict({"scope": value.scope, "rows": list(value.rows),
        "knowledge_generation": value.knowledge_generation, "control_checkpoint": value.control_checkpoint,
        "authorization_revision": value.authorization_revision, "source_revision": value.source_revision})
