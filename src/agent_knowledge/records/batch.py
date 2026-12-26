"""Bounded JSONL for local owner imports. No revision, share or policy overrides."""
import json
import re

from agent_knowledge.records.metadata_audit import actor_for
from agent_knowledge.records.model import normalize_meta, request_id, valid_id
from agent_knowledge.storage.safeio import KBError, canonical, check_local
from agent_knowledge.usage.contract import require

MAX_BYTES = 2 * 1024 * 1024


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise KBError("duplicate_field")
    return dict(pairs)


def parse_lines(stream, change_id, candidate_revision):
    request_id(change_id)
    request_id(candidate_revision)
    records, total = [], 0
    while True:
        raw = stream.readline(MAX_BYTES + 1)
        if not raw:
            break
        total += len(raw)
        number = len(records) + 1
        try:
            require(total <= MAX_BYTES and number <= 1000, "batch_limit")
            record = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
            require(type(record) is dict and {"body", "meta"} <= record.keys()
                    <= {"body", "meta", "actor_claim", "id"}, "invalid_row")
            canonical(record)
        except KBError as exc:
            raise KBError(exc.code, f"line {number}") from None
        except (ValueError, RecursionError, UnicodeError):
            raise KBError("invalid_json", f"line {number}") from None
        records.append(dict(record, change_id=change_id, candidate_revision=candidate_revision,
                            operation="submit"))
    require(bool(records), "empty_batch")
    return records


def validate_rows(service, state, requests):
    """Called inside the submit lock, after request replay and before any append."""
    seen, ids, aliases = set(), set(), set()
    existing = set()
    for eid, heads in state["heads"].items():
        for rev in heads:
            entry = state["entries"][(eid, rev)]
            if service._visible(state, entry):
                existing.add((entry["meta"]["title"].strip().casefold(), entry["body"].strip()))
    for number, row in enumerate(requests, 1):
        try:
            require(row.get("operation") == "submit" and not row.get("requested_share"),
                    "invalid_row")
            meta = normalize_meta(row["meta"], row["body"], extension_registry=service.extension_registry)
            actor_for(service.context.caller, "submit", row.get("actor_claim"), service.actor_identity)
            if "id" in row:
                key = valid_id(row["id"])
                require(key not in ids and key not in aliases and key not in state["heads"]
                        and key not in state["aliases"], "duplicate_batch_id")
                ids.add(key)
            signature = (meta["title"].strip().casefold(), row["body"].strip())
            require(signature not in seen, "duplicate_record")
            require(signature not in existing, "existing_record")
            seen.add(signature)
            for name in meta["aliases"]:
                require(name not in ids and name not in aliases and name not in state["heads"]
                        and name not in state["aliases"], "alias_conflict")
                aliases.add(name)
            for related in meta["related_ids"] + meta["replacement_ids"]:
                require(related in state["heads"] and all(
                    service._visible(state, state["entries"][(related, rev)])
                    for rev in state["heads"][related]), "invalid_relation")
            refs = set()
            for ref in meta["evidence_refs"]:
                key = (ref["source_id"], ref["id"])
                require(key not in refs, "duplicate_evidence")
                refs.add(key)
                for flag in ("required", "available", "agent_visible", "private"):
                    require(flag not in ref or type(ref[flag]) is bool, "invalid_evidence")
                require(not ref.get("required") or ref.get("available", True), "missing_evidence")
                if "sha256" in ref:
                    require(type(ref["sha256"]) is str and
                            re.fullmatch("[A-Fa-f0-9]{64}", ref["sha256"]), "invalid_evidence")
        except KBError as exc:
            raise KBError(exc.code, f"line {number}") from None
        except (TypeError, KeyError, ValueError, RecursionError):
            raise KBError("invalid_row", f"line {number}") from None


def import_batch(service, args, stdin):
    if args.input is None:
        rows = parse_lines(stdin, args.change_id, args.candidate_revision)
    else:
        path = check_local(args.input)
        require(path.is_file(), "invalid_input")
        with path.open("rb") as stream:
            rows = parse_lines(stream, args.change_id, args.candidate_revision)
    return service.submit_batch(rows, owner_import=True, preview=not args.apply, with_budget=True,
                                reviewed=getattr(args, "reviewed", None))
