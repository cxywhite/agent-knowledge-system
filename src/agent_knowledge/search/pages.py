"""Bounded projections for an already authorized, current revision."""
import re

from agent_knowledge.records.model import public_scan
from agent_knowledge.storage.safeio import KBError, canonical

LIMIT = 4096
FIELDS = ("title", "kind", "verification", "tested_scope", "verified_scope",
          "verification_date", "platforms", "component_versions", "preconditions",
          "excluded_conditions", "source_role", "finding", "learning_state", "preference", "legacy")


def size(result):
    return len(canonical(result)) + 1


def _filter_reason(ref):
    if ref.get("available", True) is not True:
        return "unavailable"
    if ref.get("private") or ref.get("visibility", "public") not in ("public", "shared"):
        return "restricted_visibility"
    if not all(re.fullmatch(r"[\w.-]{1,200}", ref[k]) for k in ("id", "source_id")):
        return "invalid_identifier"
    if public_scan({k: ref[k] for k in ("id", "source_id", "summary")}) or re.search(
            r"(?i)(?:https?://|[\\/]|@|[\x00-\x1f]|(?:token|secret|password|authorization)\s*[:=])",
            ref["summary"]):
        return "privacy_filter"
    return None


def evidence_rows(meta, *, include_unmarked=False):
    """Allow only compact, available source labels and plain summaries. No raw paths."""
    for ref in meta.get("evidence_refs", ()):
        if ref.get("agent_visible", include_unmarked) is not True or _filter_reason(ref):
            continue
        item = {k: ref[k] for k in ("id", "source_id", "summary")}
        checksum = ref.get("sha256")
        if isinstance(checksum, str) and re.fullmatch("[a-fA-F0-9]{64}", checksum):
            item["sha256"] = checksum
        yield item


def projection(entry_id, revision, updated, meta, body):
    # Older local references can be counted without exposing their summaries.
    count = sum(1 for _ in evidence_rows(meta, include_unmarked=True))
    visible = sum(1 for _ in evidence_rows(meta))
    return dict(state="review", reference_only=True, local_only=True, id=entry_id,
                revision=revision, updated_at=updated, body=body, evidence_count=count,
                evidence_available=bool(visible), evidence_pageable=visible,
                conditions={key: meta[key] for key in FIELDS if key in meta})


def evidence_page(view, number):
    if type(number) is not int or number < 1:
        raise KBError("invalid_page")
    rows = list(evidence_rows(view["meta"]))
    chunks = []
    for i, item in enumerate(rows, 1):
        text = item["summary"]
        for start in range(0, len(text), 600):
            chunks.append(dict(item, summary=text[start:start + 600], ordinal=i,
                               summary_offset=start, summary_complete=start == 0 and len(text) <= 600,
                               summary_last=start + 600 >= len(text)))
    if number > max(1, len(chunks)):
        raise KBError("invalid_page")
    return dict(state="review", reference_only=True, local_only=True,
                id=view["id"], revision=view["revision"], evidence_count=len(rows),
                page=number, next_page=number + 1 if number < len(chunks) else None,
                evidence=chunks[number - 1:number])


def body_page(full, offset):
    text = full["body"]
    if type(offset) is not int or not 0 <= offset < len(text):
        raise KBError("invalid_page")

    def piece(end):
        return dict(full, body=text[offset:end], offset=offset, total_chars=len(text),
                    complete=offset == 0 and end == len(text),
                    next_offset=end if end < len(text) else None)

    # The last page may have a shorter cursor than its predecessor.
    end = min(len(text), offset + LIMIT)
    if size(piece(end)) <= LIMIT:
        return piece(end)
    lo, hi = offset, end
    while hi - lo > 1:
        mid = (hi + lo) // 2
        if size(piece(mid)) <= LIMIT:
            lo = mid
        else:
            hi = mid
    if lo == offset:
        raise KBError("conditions_too_large")
    return piece(lo)


def budget(full):
    required = size(full)
    mode = "selected"
    if required > LIMIT:
        mode = "selected-page"
        if size(dict(full, body="", offset=len(full["body"]), total_chars=len(full["body"]),
                     complete=False, next_offset=len(full["body"]))) + 6 > LIMIT:
            mode = "owner-read"
    return dict(required_bytes=required, excess_bytes=max(0, required - LIMIT),
                limit=LIMIT, mode=mode)


def entry_budget(entry, body, *, owner_details=False):
    full = projection(entry["id"], entry["revision"], entry.get("audit", {}).get("updated_at"),
                      entry["meta"], body)
    # Legacy unmarked references are not requests to expose evidence.
    marked_visible = sum(ref.get("agent_visible") is True
                         for ref in entry["meta"].get("evidence_refs", ()))
    filtered = marked_visible - full["evidence_pageable"]
    details = {}
    if filtered and owner_details:
        details["filtered_refs"] = [
            dict(ordinal=i, reason=reason)
            for i, ref in enumerate(entry["meta"]["evidence_refs"], 1)
            if ref.get("agent_visible") is True and (reason := _filter_reason(ref))]
    return dict(budget(full), **details, evidence_count=full["evidence_count"],
                evidence_available=full["evidence_available"],
                evidence_pageable=full["evidence_pageable"],
                evidence_filtered=filtered,
                warnings=["agent_visible_evidence_filtered"] if filtered else [])
