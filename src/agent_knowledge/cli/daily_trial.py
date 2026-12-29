"""Reader and explicit, typed trial feedback. The launcher binds root and role."""
from collections import Counter
from datetime import datetime, timezone
import json
import re
import sys
from uuid import UUID, uuid4

from agent_knowledge.cli.daily import _reader
from agent_knowledge.records.batch import unique
from agent_knowledge.records.model import valid_id
from agent_knowledge.search.agent import run
from agent_knowledge.search.caution import survey
from agent_knowledge.search.lookup import parse
from agent_knowledge.search.pages import LIMIT
from agent_knowledge.search.reading_order import reading_order
from agent_knowledge.search.task_review import next_excerpt
from agent_knowledge.storage.safeio import KBError, canonical, check_local, read_bytes, safe_path, write_new
from agent_knowledge.usage.contract import require, sha


def _input(limit):
    raw = sys.stdin.buffer.read(limit + 1)
    require(0 < len(raw) <= limit, "invalid_query")
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    require(type(obj) is dict, "invalid_query")
    return obj


def _locate(terms, text):
    # Literal positions are navigation aids, including for negated statements.
    found = {}
    for i, term in enumerate(terms):
        pattern = re.escape(term)
        if term.isascii():
            pattern = r"(?<![A-Za-z0-9_])" + pattern + r"(?![A-Za-z0-9_])"
        hit = re.search(pattern, text, flags=re.IGNORECASE | re.ASCII)
        if hit:
            found[i] = hit.start()
    return found


def _focus(root, entry, revision):
    """Check one selected body. Never treat missing words as missing facts."""
    request = _input(2048)
    need = request.pop("need", None)
    require(type(need) is list and 1 <= len(need) <= 4 and
            all(type(t) is str and t == t.strip() and t.isprintable()
                and 0 < len(t) <= 40 for t in need) and len(set(need)) == len(need), "invalid_query")
    selection = (valid_id(entry), sha(revision))
    query = canonical(parse(canonical(request)))
    hits = json.loads(run(query, root=root))
    if hits["state"] != "review":
        return hits
    active = {(r["id"], r["revision"]): r for r in hits["matches"]
              if r["lifecycle"] == "active" and not r["disputed"] and r["evidence"] != "hints_only"}
    if selection not in active:
        return dict(state="review_required", reference_only=True)
    body = json.loads(run(b"", selection, root=root))
    if body["state"] != "review":
        return body
    positions = _locate(need, body["body"])
    missing = set(range(len(need))) - positions.keys()
    refs = reading_order(list(active), allowed=set(active))
    covers = {ref: set(_locate(need, item["title"])) for ref, item in active.items()}
    suggestion = next_excerpt(refs, covers, [selection], missing)
    # A changed shortlist invalidates the plan. Authorize the next read separately.
    if json.loads(run(query, root=root)) != hits:
        return dict(state="review_required", reference_only=True)
    hint = None if suggestion is None else dict(id=suggestion[0], revision=suggestion[1])
    return dict(state="review", local_only=True, reference_only=True, id=entry, revision=revision,
                literal_offsets=[positions.get(i) for i in range(len(need))],
                next_title_hint=hint, requires_context=True)


def reader(root, args, release, timings=None):
    if args == ["version"]:
        return dict(state="ready", release=release, role="reader", automatic_models=False,
                    features=["lookup", "read", "selected-page", "evidence", "focus", "health", "neighbors", "lookup-timing"])
    if args == ["lookup-timing"]:
        from agent_knowledge.metrics.lookup_timing import measure_lookup
        return measure_lookup(root, sys.stdin.buffer.read(2049), timings)
    if len(args) == 3 and args[0] == "focus":
        result = _focus(root, *args[1:])
    elif len(args) == 3 and args[0] == "neighbors":
        from agent_knowledge.records.service import Service
        from agent_knowledge.search.neighbors import neighbors
        from agent_knowledge.storage.store import Store

        entry, revision = valid_id(args[1]), sha(args[2])
        try:
            result = neighbors(Service(Store(root, read_only=True)), entry, revision)
        except KBError as exc:
            if exc.code in {"lock_access_denied", "lock_unavailable", "writer_busy"}:
                return dict(state=exc.code)
            return dict(state="unavailable")
    else:
        result = json.loads(_reader(root, args))
    if not args and result["state"] in ("review", "no_candidate"):
        # A local random ID for one optional card, never persisted by a lookup.
        result.update(release=release, trial_id=str(uuid4()))
        if len(canonical(result)) + 1 > LIMIT:
            result.pop("trial_id")
            result.pop("release")
    return result


def _id(value):
    require(type(value) is str and len(value) == 36 and str(UUID(value)) == value
            and UUID(value).version == 4, "invalid_card")
    return value


def _validate(card):
    fields = {"client", "rating", "issue", "suggest", "outcome"}
    require(type(card) is dict and set(card) == fields | {"trial_id", "mode", "model"},
            "invalid_card")
    _id(card["trial_id"])
    require(card["mode"] in ("lookup", "read", "focus", "page", "evidence"), "invalid_card")
    require(card["model"] in (None, "gpt-6", "gpt-5", "deepseek-v4", "other"), "invalid_card")
    survey([{k: card[k] for k in fields}])


def _prior(folder, event, release):
    data = json.loads(read_bytes(folder, event + ".json", max_bytes=1024),
                      object_pairs_hook=unique)
    require(type(data) is dict and set(data) == {"release", "utc", "card"} and
            data["release"] == release and data["card"]["trial_id"] == event, "invalid_card")
    _validate(data["card"])
    return data["card"]


def feedback(folder, args, release):
    check_local(folder)
    if args == ["summary"]:
        counts = {k: Counter() for k in ("client", "mode", "model", "rating", "outcome", "issue", "suggest")}
        total = 0
        for path in folder.iterdir():
            if path.suffix != ".json":
                continue
            card = _prior(folder, _id(path.stem), release)
            for key, bucket in counts.items():
                bucket[str(card[key] or "unknown")] += 1
            total += 1
        return dict(state="summary", release=release, responses=total, self_reported=True,
                    counts=counts)
    require(args == ["record"], "invalid_card")
    card = _input(768)
    _validate(card)
    event = card["trial_id"]
    name = event + ".json"
    if not safe_path(folder, name).exists():
        data = canonical(dict(release=release, utc=datetime.now(timezone.utc).isoformat(), card=card))
        try:
            write_new(folder, name, data)
        except KBError as exc:
            if exc.code != "target_exists":
                raise
    if _prior(folder, event, release) != card:
        return dict(state="conflict")
    return dict(state="recorded", release=release, trial_id=event)


def main(root, role, argv, release, timings=None):
    try:
        if role == "reader":
            result = reader(root, argv, release, timings)
        elif role == "feedback":
            result = feedback(root, argv, release)
        else:
            raise ValueError()
        wire = canonical(result) + b"\n"
        require(len(wire) <= LIMIT, "budget_blocked")
    except (ValueError, TypeError, KBError, UnicodeError, RecursionError):
        wire = b'{"state":"invalid_request"}\n'
    sys.stdout.buffer.write(wire)
    measured = json.loads(wire)
    if measured["state"] == "measured":
        return 0 if measured["lookup_state"] in ("review", "no_candidate") else 2
    return 0 if measured["state"] in ("ready", "review", "no_candidate",
                                             "summary", "recorded") else 2
