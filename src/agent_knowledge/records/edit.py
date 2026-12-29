"""Owner-only, generation-pinned preparation for a complete record revision."""
import copy
import json
import re

from agent_knowledge.records.batch import unique
from agent_knowledge.records.model import valid_id
from agent_knowledge.storage.safeio import KBError, canonical, digest


def editable(service, state, entry_id, base_revision, generation):
    """Check the exact current private record without projecting away metadata."""
    valid_id(entry_id)
    if not isinstance(base_revision, str) or not re.fullmatch(r"[0-9a-f]{64}", base_revision):
        raise KBError("invalid_revision")
    if generation is not None and (not isinstance(generation, str)
            or not re.fullmatch(r"[0-9a-f]{64}", generation)):
        raise KBError("invalid_generation")
    if (service.context.caller != service.store.initial_policy["owner"]
            or state["policy"].get("owner") != service.context.caller):
        raise KBError("unavailable")
    service._profile(state, "write")
    if state["heads"].get(entry_id) != {base_revision}:
        raise KBError("stale_base_revision")
    entry = state["entries"][(entry_id, base_revision)]
    if not service._visible(state, entry) or entry["scope"]["visibility"] != "private":
        raise KBError("unavailable")
    overlay = service._overlay(state, entry)
    from agent_knowledge.structure.projection import routed_revision
    if (state["snapshot"]["incomplete"] or routed_revision(state, entry_id, base_revision)
            or overlay["lifecycle"] != "active" or overlay["disputes"]
            or entry["meta"].get("dispute_refs")):
        raise KBError("review_required")
    if generation is not None and generation != state["snapshot"]["generation"]:
        raise KBError("generation_changed")
    # Never return a silently filtered editing document. Hidden dependencies block it.
    for related in entry["meta"].get("related_ids", []) + entry["meta"].get("replacement_ids", []):
        heads = state["heads"].get(related, set())
        if not heads or not all(service._visible(state, state["entries"][(related, rev)]) for rev in heads):
            raise KBError("unavailable")
    return entry


def read_request(stream):
    raw = stream.read(16385)
    if len(raw) > 16384:
        raise KBError("size_limit")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        canonical(value)
    except (ValueError, UnicodeError, RecursionError):
        raise KBError("invalid_json") from None
    return value


def prepare(service, request):
    if (type(request) is not dict or set(request) - {"id", "base_revision", "offset", "generation"}
            or not {"id", "base_revision"} <= set(request)):
        raise KBError("invalid_request")
    offset = request.get("offset", 0)
    if type(offset) is not int or offset < 0 or (offset and request.get("generation") is None):
        raise KBError("invalid_page")
    with service.store.locked():
        state = service._state()
        entry = editable(service, state, request["id"], request["base_revision"], request.get("generation"))
        generation = state["snapshot"]["generation"]
        document = dict(id=entry["id"], base_revision=entry["revision"],
                        space=entry["scope"]["space"], project=entry["scope"]["project"],
                        edit_generation=generation, body=entry["body"], meta=copy.deepcopy(entry["meta"]))
        raw = canonical(document)
        text = raw.decode("utf-8")
        if offset >= len(text):
            raise KBError("invalid_page")
        end = min(offset + 500, len(text))
        result = dict(state="edit_prepared", id=entry["id"], base_revision=entry["revision"],
                      generation=generation, document_sha256=digest(raw), offset=offset,
                      total_chars=len(text), local_only=True, scope=copy.deepcopy(entry["scope"]))
        while end > offset:
            result.update(text=text[offset:end], next_offset=end if end < len(text) else None)
            if len(canonical(dict(ok=True, result=result))) + 1 <= 4096:
                return result
            end -= 1
        raise KBError("budget_blocked")
