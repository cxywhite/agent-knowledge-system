"""Read-only retrieval trial. No query log, model, learned state or policy changes."""
from collections import Counter
import json

from agent_knowledge.search.lookup import lookup, parse, tokens
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.structure.projection import routed_revision
from agent_knowledge.usage.contract import require


def screen(request, result):
    """Use query evidence alone for the trial threshold, never count hints as proof."""
    if result["state"] != "review":
        return dict(result, matches=[])
    live = [m for m in result["matches"] if m["lifecycle"] == "active" and not m["disputed"]]
    if not live:
        return dict(result, state="review_required", matches=[])
    size = len(tokens(request["q"]))
    strong = [m for m in live if m["evidence"] == "exact" or (
        m["evidence"] != "hints_only" and m["query_terms"] >= 2
        and 3 * m["query_terms"] >= 2 * size)]
    if not strong:
        out = dict(result, state="clarify", reason="weak_query_evidence", matches=[])
        # Show at most one hint-supported lead, outside the reviewable matches.
        for item in live:
            if item["hint_terms"] >= 2:
                out["lead"] = item
                break
        return out
    return dict(result, matches=strong)


def _current(service, state, key):
    eid, revision = key
    if revision not in state["heads"].get(eid, ()) or routed_revision(state, eid, revision):
        return False
    entry = state["entries"][key]
    if not service._visible(state, entry):
        return False
    control = service._overlay(state, entry)
    meta = entry["meta"]
    return (control["lifecycle"] == "active" and not control.get("disputes")
            and not meta.get("dispute_refs") and not meta.get("required_extensions"))


def _snapshot(service):
    with service.store.locked():
        state = service._state()
        service._profile(state)
        require(not state["snapshot"]["incomplete"], "unavailable")
        return state


def _same(service, state):
    with service.store.locked():
        snapshot = service.store.snapshot()
        require(not snapshot["incomplete"] and
                snapshot["generation"] == state["snapshot"]["generation"], "changed_snapshot")


def _results(service, state, request):
    result = lookup(service, request)
    if result["state"] == "review":
        for item in result["matches"]:
            if not _current(service, state, (item["id"], item["revision"])):
                item["disputed"] = True
    return result, screen(request, result)


def cautious(service, raw):
    request = parse(raw)
    state = _snapshot(service)
    _, result = _results(service, state, request)
    _same(service, state)
    return result


def _alias_cases(service, state, start, limit):
    """Read one page of active revisions. Never invent a test from a title."""
    keys = sorted((eid, rev) for eid, heads in state["heads"].items() for rev in heads
                  if _current(service, state, (eid, rev)))
    cases = []
    skipped = 0
    for key in keys[start:start + limit]:
        aliases = state["entries"][key]["meta"].get("question_aliases", [])
        for question in aliases:
            try:
                request = parse(canonical({"q": question}))
            except KBError:
                continue
            cases.append((request, key))
            break
        else:
            skipped += 1
    return cases, dict(eligible=len(keys), start=start, missing_alias=skipped,
                       more=start + limit < len(keys))


def _external_cases(service, state, rows):
    cases, seen = [], set()
    for row in rows:
        require(type(row) is dict and set(row) == {"request", "expected"}, "bad_case")
        request = parse(canonical(row["request"]))
        fingerprint = canonical(request)
        require(fingerprint not in seen, "repeated_case")
        seen.add(fingerprint)
        label = row["expected"]
        target = None
        if label is not None:
            require(type(label) is dict and set(label) == {"id", "revision"}
                    and all(type(v) is str for v in label.values()), "bad_case")
            target = label["id"], label["revision"]
            require(_current(service, state, target), "check_labels")
        cases.append((request, target))
    return cases


def replay(service, rows=None, *, start=0, limit=32):
    """Keep answer labels outside candidate generation. Abort on changed visibility."""
    require(type(start) is int and start >= 0 and type(limit) is int and 1 <= limit <= 64,
            "invalid_limit")
    state = _snapshot(service)
    require(state["index_content_generation"] == state["content_generation"], "incomplete")
    if rows is None:
        cases, detail = _alias_cases(service, state, start, limit)
        kind = "registered"
    else:
        require(type(rows) is list and 1 <= len(rows) <= 64 and start == 0, "bad_case")
        cases, detail = _external_cases(service, state, rows), {}
        kind = "external_labels"
    scores = {name: dict(top1=0, top3=0, negative_hits=0, clarify=0, blocked=0,
                         positive_leads=0, negative_leads=0)
              for name in ("baseline", "cautious")}
    for request, target in cases:
        baseline, trial = _results(service, state, request)
        for name, result in (("baseline", baseline), ("cautious", trial)):
            require(result["state"] in {"review", "review_required", "no_candidate", "clarify"},
                    "incomplete")
            keys = [(m["id"], m["revision"]) for m in result["matches"]
                    if m["lifecycle"] == "active" and not m["disputed"]]
            tally = scores[name]
            tally["clarify"] += result["state"] == "clarify"
            tally["blocked"] += result["state"] == "review_required"
            lead = result.get("lead")
            if lead and target is None:
                tally["negative_leads"] += 1
            elif lead and (lead["id"], lead["revision"]) == target:
                tally["positive_leads"] += 1
            if target is None:
                tally["negative_hits"] += bool(keys)
            else:
                tally["top1"] += keys[:1] == [target]
                tally["top3"] += target in keys
    _same(service, state)
    negatives = sum(target is None for _, target in cases)
    return dict(kind=kind, positives=len(cases) - negatives, negatives=negatives,
                scores=scores, **detail)


def lines(stream):
    def unique(pairs):
        require(len(pairs) == len(dict(pairs)), "duplicate_field")
        return dict(pairs)
    rows = []
    while True:
        raw = stream.readline(4097)
        if not raw:
            break
        require(len(rows) < 64 and len(raw) <= 4096, "batch_limit")
        rows.append(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
    require(bool(rows), "empty_batch")
    return rows


def survey(rows):
    """No free text, session identifiers, agent instructions or raw query in rollups."""
    choices = {
        "client": {"codex", "dsh", "other"},
        "outcome": {"used", "partial", "unused", "unverified"},
        "issue": {"none", "miss", "noise", "ranking", "outdated", "conflict", "cost", "scope"},
        "suggest": {"none", "alias", "filter", "rerank", "revise", "split", "merge", "shorten", "review"},
    }
    require(type(rows) is list and 1 <= len(rows) <= 64, "batch_limit")
    counts = {key: Counter() for key in [*choices, "rating"]}
    for row in rows:
        require(type(row) is dict and set(row) == set(counts), "invalid_feedback")
        require(type(row["rating"]) is int and 1 <= row["rating"] <= 5, "invalid_feedback")
        for field, allowed in choices.items():
            require(type(row[field]) is str and row[field] in allowed, "invalid_feedback")
        for field in counts:
            counts[field][str(row[field])] += 1
    return dict(responses=len(rows), distribution=counts)
