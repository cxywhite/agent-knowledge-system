"""Optional, local audit data for trial cards. Never a grant or a ranking signal."""
from datetime import datetime, timezone
import re
from uuid import UUID

from agent_knowledge.records.metadata_audit import timestamp
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.usage.contract import require

FIELDS = {"schema", "event_id", "occurred_at", "agent", "client", "model",
          "origin", "run", "valid_from", "valid_until", "strategy"}
MODEL = re.compile(r"(?:gpt|o[134]|deepseek|claude|gemini|qwen|llama|mistral)"
                   r"(?:[-.][a-z0-9]{1,12}){0,6}")


def _check(value):
    require(value, "invalid_trace")


def _location(value):
    _check(type(value) is dict and set(value) == {"node", "container", "project"})
    for name, label in value.items():
        _check(label is None or (type(label) is str and
               re.fullmatch(name + r"-[a-z]{2,8}", label)))


def _time(value):
    dt = timestamp(value)
    _check(dt.utcoffset().total_seconds() == 0 and value.endswith("Z"))
    return dt


def validate(trace):
    _check(type(trace) is dict and set(trace) == FIELDS)
    _check(trace["schema"] == "trial-trace/1")
    identifier = trace["event_id"]
    _check(type(identifier) is str and len(identifier) == 36)
    try:
        parsed = UUID(identifier)
    except ValueError:
        _check(False)
    _check(parsed.version == 4 and str(parsed) == identifier)
    _time(trace["occurred_at"])
    _check(trace["client"] in ("codex", "dsh", "other"))
    _check(trace["strategy"] in ("lexical", "cautious", "semantic", "hybrid", "unknown"))
    _check(type(trace["agent"]) is str and re.fullmatch(r"agent-[0-9a-f]{8}", trace["agent"]))
    model = trace["model"]
    _check(model is None or (type(model) is str and len(model) <= 48 and MODEL.fullmatch(model)))
    _location(trace["origin"])
    _location(trace["run"])
    start, end = [_time(trace[k]) if trace[k] is not None else None
                  for k in ("valid_from", "valid_until")]
    _check(start is None or end is None or start < end)


def unpack(rows):
    """Keep provenance out of retrieval requests and survey scores."""
    _check(type(rows) is list and 1 <= len(rows) <= 64)
    clean, seen = [], set()
    unknown_models = 0
    for row in rows:
        _check(type(row) is dict)
        if "trace" in row:
            trace = row["trace"]
            validate(trace)
            _check("client" not in row or trace["client"] == row["client"])
            _check(trace["event_id"] not in seen)
            seen.add(trace["event_id"])
            unknown_models += int(trace["model"] is None)
        clean.append({k: v for k, v in row.items() if k != "trace"})
    if not seen:
        return clean, {}
    return clean, dict(audit=dict(traced=len(seen), untraced=len(rows)-len(seen),
                                  unknown_models=unknown_models, identity="self_reported",
                                  processed_at=datetime.now(timezone.utc).isoformat(),
                                  batch_digest=digest(canonical(rows))))
