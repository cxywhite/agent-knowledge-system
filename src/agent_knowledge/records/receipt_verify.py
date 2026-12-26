"""Owner-only receipt readback. No writes, bodies, or request replay."""
import json
import re
import time

from agent_knowledge.records.model import logical_name, request_id
from agent_knowledge.search.pages import entry_budget, evidence_rows
from agent_knowledge.storage.safeio import KBError, digest
from agent_knowledge.structure.projection import routed_revision
from agent_knowledge.usage.contract import require


def read_request(stream):
    from agent_knowledge.records.batch import unique
    raw = stream.read(16385)
    require(len(raw) <= 16384, "size_limit")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError):
        raise KBError("invalid_json") from None


def probe_import(service, request):
    """Check target ranks on one generation without returning query text or other hits."""
    from agent_knowledge.search.index import _normalize
    from agent_knowledge.search.lookup import parse, rank, search_scope
    from agent_knowledge.storage.safeio import canonical

    require(type(request) is dict and set(request) <= {
        "change_id", "candidate_revision", "generation", "queries"}, "invalid_request")
    change = request_id(request.get("change_id"))
    candidate = request_id(request.get("candidate_revision", "1"))
    generation = request.get("generation")
    require(type(generation) is str and re.fullmatch("[a-f0-9]{64}", generation), "invalid_generation")
    queries = request.get("queries")
    require(type(queries) is list and 1 <= len(queries) <= 10, "invalid_request")
    for item in queries:
        require(type(item) is dict and set(item) == {"line", "q", "kind"}
                and type(item["line"]) is int and 1 <= item["line"] <= 1000
                and item["kind"] in ("alias", "natural", "independent", "follow_up"), "invalid_request")
        parse(canonical({"q": item["q"]}))
    owner = service.store.initial_policy["owner"]
    require(service.context.caller == owner, "unavailable")
    with service.store.locked():
        state = service._state()
        profile = service._profile(state)
        require(state["policy"].get("owner") == owner and "personal" in profile["spaces"], "unavailable")
        if generation != state["snapshot"]["generation"]:
            return dict(state="generation_changed", next_action="restart_verification", writes=0)
        if state["snapshot"]["incomplete"] or state["index_content_generation"] != state["content_generation"]:
            return dict(state="not_evaluable", writes=0)
        previous = state["requests"].get(service._key("submit", "personal", change, candidate))
        if previous is None:
            return dict(state="not_acknowledged", writes=0)
        service._check_receipt_scope(state, previous["result"])
        refs = previous["result"]["entries"]
        segments, allowed = search_scope(service, state)
        results = []
        for number, item in enumerate(queries, 1):
            line = item["line"]
            require(line <= len(refs), "invalid_request")
            ref = refs[line - 1]
            key = ref["id"], ref["revision"]
            entry = state["entries"][key]
            meta = entry["meta"]
            control = service._overlay(state, entry)
            row = dict(number=number, line=line, kind=item["kind"], state="not_evaluable", rank=None)
            results.append(row)
            if (key not in allowed or control["lifecycle"] != "active" or control["disputes"]
                    or meta.get("dispute_refs") or meta.get("required_extensions")):
                continue
            query = _normalize(item["q"].strip())
            aliases = meta.get("question_aliases", []) + meta.get("aliases", [])
            hits = rank(segments, allowed, {"q": item["q"]}, limit=3)
            pos = next((i for i, hit in enumerate(hits, 1) if (hit["id"], hit["revision"]) == key), None)
            row.update(state="hit" if pos else "miss", rank=pos,
                       exact_title=query == _normalize(meta["title"]),
                       registered_alias=any(query == _normalize(alias) for alias in aliases))
        return dict(state="probed", generation=generation, results=results, writes=0)


def verify_import(service, request):
    require(type(request) is dict and set(request) <= {
        "change_id", "candidate_revision", "operation", "space",
        "offset", "generation", "page_size", "expected_bodies"}, "invalid_request")
    change = request_id(request.get("change_id"))
    candidate = request_id(request.get("candidate_revision", "1"))
    operation = request.get("operation", "submit")
    require(operation in ("submit", "revise", "migrate"), "invalid_operation")
    space = logical_name(request.get("space", "personal"))
    offset, size = request.get("offset", 0), request.get("page_size", 20)
    require(type(offset) is int and 0 <= offset < 1000 and
            type(size) is int and 1 <= size <= 25, "invalid_page")
    generation = request.get("generation")
    require((generation is None and offset == 0) or
            (type(generation) is str and re.fullmatch("[a-f0-9]{64}", generation)),
            "invalid_generation")
    expected = request.get("expected_bodies", [])
    require(type(expected) is list and len(expected) <= size, "invalid_expected_bodies")
    hashes = {}
    for item in expected:
        require(type(item) is dict and set(item) == {"line", "sha256"}, "invalid_expected_bodies")
        line, pin = item["line"], item["sha256"]
        require(type(line) is int and offset < line <= offset + size and line not in hashes
                and type(pin) is str and re.fullmatch("[a-f0-9]{64}", pin), "invalid_expected_bodies")
        hashes[line] = pin
    owner = service.store.initial_policy["owner"]
    require(service.context.caller == owner, "unavailable")
    with service.store.locked():
        state = service._state()
        profile = service._profile(state)
        require(state["policy"].get("owner") == owner and space in profile["spaces"], "unavailable")
        current = state["snapshot"]["generation"]
        if generation is not None and generation != current:
            return dict(state="generation_changed", next_action="restart_verification", writes=0)
        previous = state["requests"].get(service._key(operation, space, change, candidate))
        if previous is None:
            return dict(state="not_acknowledged", next_action="reconcile_original_operation", writes=0)
        result = previous["result"]
        service._check_receipt_scope(state, result)
        refs = result.get("entries", [])
        require(0 < len(refs) <= 1000 and offset < len(refs), "invalid_page")
        require(all(line <= len(refs) for line in hashes), "invalid_expected_bodies")
        # Read committed bytes again, rather than trusting cached decoded text.
        wanted = {(r["id"], r["revision"]) for r in refs[offset:offset + size]}
        objects = {}
        for record in state["snapshot"]["events"]:
            event = record["event"]
            if event["type"] == "entries":
                for i, entry in enumerate(event["entries"]):
                    key = entry["id"], entry["revision"]
                    if key in wanted:
                        objects[key] = event["_objects"][f"body-{i}"]
        counts = dict(checked=0, current_revision=0, body_integrity=0,
                      expected_matched=0, expected_missing=0, evidence_pageable=0,
                      evidence_filtered=0, active_uncontested=0)
        anomalies = []
        sources = set()
        started = time.monotonic()
        for index in range(offset, min(offset + size, len(refs))):
            if counts["checked"] and time.monotonic() - started >= 2:
                break
            ref, line = refs[index], index + 1
            key = ref["id"], ref["revision"]
            entry = state["entries"][key]
            reasons = []
            latest = state["heads"].get(ref["id"]) == {ref["revision"]}
            latest = latest and not routed_revision(state, *key)
            counts["current_revision"] += int(latest)
            if not latest:
                reasons.append("revision_not_current")
            overlay = service._overlay(state, entry)
            usable = (overlay["lifecycle"] == "active" and not overlay["disputes"]
                      and not entry["meta"].get("dispute_refs"))
            counts["active_uncontested"] += int(usable)
            if not usable:
                reasons.append("inactive_or_disputed")
            if key not in objects:
                raise KBError("integrity_error")
            raw = service.store.get_object(objects[key])
            if raw != entry["body"].encode("utf-8"):
                raise KBError("integrity_error")
            counts["body_integrity"] += 1
            if line in hashes:
                matched = digest(raw) == hashes[line]
                counts["expected_matched"] += int(matched)
                if not matched:
                    reasons.append("expected_body_mismatch")
            else:
                counts["expected_missing"] += 1
            reading = entry_budget(entry, entry["body"])
            sources.update(row["source_id"] for row in evidence_rows(entry["meta"]))
            counts["evidence_pageable"] += reading["evidence_pageable"]
            counts["evidence_filtered"] += reading["evidence_filtered"]
            if reading["evidence_filtered"]:
                reasons.append("visible_evidence_filtered")
            if reading["mode"] == "owner-read":
                reasons.append("reader_budget_blocked")
            if entry["meta"].get("required_extensions"):
                reasons.append("unsupported_extension_use")
            if reasons:
                anomalies.append(dict(line=line, reasons=reasons))
            counts["checked"] += 1
        following = offset + counts["checked"]
        counts["distinct_pageable_sources_on_page"] = len(sources)
        indexed = state["index_content_generation"] == state["content_generation"]
        incomplete = bool(state["snapshot"]["incomplete"])
        return dict(state="review_required" if anomalies or not indexed or incomplete else "verified",
                    committed=True, current_scope=True, generation=current,
                    total=len(refs), offset=offset, counts=counts, anomalies=anomalies,
                    index_current=indexed, incomplete_artifacts=incomplete,
                    next_offset=following if following < len(refs) else None,
                    complete=following == len(refs), expected_encoding="utf-8-exact", writes=0)
