"""Static discovery for trusted, installed launchers.

describe() performs no I/O and imports no business modules. The launcher supplies
its verified release and package digest, calls this before its root guard, and
serializes a returned dict as UTF-8 JSON with one final LF. None delegates an
existing business command, including its argument validation, unchanged.

These pages describe parser shapes. x-* annotations and semantic_checks document
checks that JSON Schema alone does not perform. References are local catalog
names, resolved by calling schema NAME in the same role; never fetch a URI.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re

_LIMIT = 4096
_DRAFT = "https://json-schema.org/draft/2020-12/schema"
_PREFIX = "urn:agent-knowledge:cli:"
_STATIC = ("version", "capabilities", "schema")
_BUSINESS = {
    "basic-reader": ("lookup", "read", "selected-page", "evidence", "health"),
    "trial-reader": ("lookup", "read", "selected-page", "evidence", "health", "focus", "neighbors", "lookup-timing"),
    "owner": ("submit", "revise", "edit-prepare", "import-jsonl", "verify-import", "status", "diagnose", "index"),
    "feedback": ("record", "summary"),
}
_OWNER_PAGES = (
    "metadata", "evidence", "actor", "conditions", "extensions",
    "metadata-lists", "metadata-details", "import-row", "import-evidence",
    "expected-bodies", "revise-body", "revise-edit", "probe-import",
)
_SHA = {"type": "string", "pattern": "^[0-9a-f]{64}$", "minLength": 64, "maxLength": 64}
_UUID = {"type": "string", "pattern": "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}
_REQUEST_ID = {"type": "string", "minLength": 1, "maxLength": 96,
               "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$"}
_LOGICAL = {"type": "string", "minLength": 1, "maxLength": 64,
            "pattern": "^[a-z][a-z0-9-]{0,63}$"}
_SEGMENT = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
_NAMESPACE = rf"(?:{_SEGMENT}\.)+v(?:0|[1-9][0-9]*)"


def _ref(name):
    return {"$ref": _PREFIX + name}


def _object(properties, required=(), *, extra=False):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": extra}


def _array(items, maximum=None, minimum=0):
    value = {"type": "array", "items": items, "minItems": minimum}
    if maximum is not None:
        value["maxItems"] = maximum
    return value


def _text(maximum, required=False):
    value = {"type": "string", "maxLength": maximum, "not": {"pattern": "\u0000"}}
    if required:
        value.update(minLength=1, pattern=r"\S", **{"x-nonblank": "Python str.strip"})
    return value


def _enum(*values):
    return {"enum": list(values)}


def _args(*items):
    return {"type": "array", "prefixItems": [
        {"const": item} if type(item) is str else item for item in items
    ], "items": False, "minItems": len(items), "maxItems": len(items)}


def _page(shape, *, links=(), checks=(), errors=None):
    return {"input_schema": shape, "related_schemas": list(links),
            "runtime_validation": "required_for_business_inputs",
            "semantic_checks": list(checks), "common_errors": errors or {}}


def _command(argv, stdin=None, *, links=(), checks=(), errors=None):
    # The schema describes argv plus the decoded stdin value, not a new wire envelope.
    props = {"argv": argv}
    required = ["argv"]
    if stdin is not None:
        props["stdin"] = stdin
        required.append("stdin")
    return _page(_object(props, required), links=links, checks=checks, errors=errors)


def _names(profile):
    return sorted(set(_BUSINESS[profile] + _STATIC +
                      (_OWNER_PAGES if profile == "owner" else ())))


def _commands(profile):
    result = {}
    for name in _BUSINESS[profile] + _STATIC:
        argv = [] if name == "lookup" else [name]
        input_info = {"channel": "none"}
        if name in ("read", "focus", "neighbors", "selected-page", "evidence") and profile.endswith("reader"):
            argv += ["<ID>", "<REVISION>"]
            if name in ("selected-page", "evidence"):
                argv += ["<OFFSET>" if name == "selected-page" else "<PAGE>"]
        if name == "schema":
            argv += ["<NAME>"]
        if name == "import-jsonl":
            argv += ["--change-id", "<CHANGE_ID>"]
        maximum = {"lookup": 2048, "lookup-timing": 2048, "focus": 2048, "submit": 2097152,
                   "revise": 2097152, "import-jsonl": 2097152,
                   "verify-import": 16384, "edit-prepare": 16384, "record": 768}.get(name)
        if maximum is not None:
            input_info = {"channel": "stdin", "encoding": "utf-8-sig",
                          "format": "jsonl" if name == "import-jsonl" else "json",
                          "max_bytes": maximum}
        result[name] = {"argv": argv, "input": input_info, "schema": name}
    if profile == "owner":
        result["status"]["lock_mode"] = "read_only"
        result["verify-import"].update(lock_mode="read_only", probe_schema="probe-import")
        result["revise"]["body_only_schema"] = "revise-body"
        result["revise"]["reviewed_edit_schema"] = "revise-edit"
        result["edit-prepare"].update(lock_mode="read_only", response_bytes=4096)
        result["status"]["argv_variants"] = [
            ["status"], ["status", "<submit|revise>", "<CHANGE_ID>", "<CANDIDATE_REVISION>"]]
        base = result["import-jsonl"]["argv"]
        result["import-jsonl"]["argv_variants"] = [
            base, base + ["--apply"], base + ["--candidate-revision", "<CANDIDATE_REVISION>"],
            base + ["--candidate-revision", "<CANDIDATE_REVISION>", "--apply"],
            base + ["--reviewed", "<SHA256>", "--apply"],
            base + ["--candidate-revision", "<CANDIDATE_REVISION>", "--reviewed", "<SHA256>", "--apply"]]
        result["import-jsonl"]["input"]["max_lines"] = 1000
        result["import-jsonl"]["default_mode"] = "preview"
    return result


def _query():
    return _object({
        "q": {"type": "string", "minLength": 1, "maxLength": 240},
        "hints": _array({"type": "string", "minLength": 1, "maxLength": 40}, 4),
        "must": _array({"type": "string", "minLength": 1, "maxLength": 40}, 4),
    }, ("q",))


def _reader_page(name, profile):
    errors = {"unavailable": "owner_check_store", "writer_busy": "wait_for_writer",
              "lock_access_denied": "owner_check_access", "lock_unavailable": "owner_check_lock"}
    if profile == "trial-reader":
        errors["invalid_request"] = "read_command_schema"
    if name in ("lookup", "focus", "lookup-timing"):
        payload = _query()
        checks = [
            "UTF-8 bytes include BOM and whitespace; duplicate JSON fields are rejected.",
            "q/hints/must must be printable, nonblank, surrogate-free and yield index terms; lengths precede strip.",
            "hints/must default to []; duplicates are removed after strip.",
            "Each must value must be one index token after NFKC/casefold; all must filters apply.",
        ]
        errors.update(invalid_query="read_command_schema", incomplete="owner_check_index")
        argv = _args()
        if name == "lookup-timing":
            argv = _args(name)
            checks += ["Opt-in observation of the same native lookup; no persistent diagnostics or models.",
                       "Returns sequential nanosecond intervals and the normal result digest before trial identifiers.",
                       "lock_acquire includes lock setup and waiting; snapshot_validation runs while held.",
                       "Interpreter startup, final diagnostic serialization and stdout delivery are excluded."]
        if name == "focus":
            payload["properties"]["need"] = dict(
                _array({"type": "string", "minLength": 1, "maxLength": 40}, 4, 1),
                uniqueItems=True)
            payload["required"].append("need")
            argv = _args("focus", _UUID, _SHA)
            checks += ["need is printable, already stripped and distinct; no token requirement.",
                       "Selection must remain an active, undisputed, query-supported candidate; offsets are literal character positions."]
            errors["review_required"] = "review_current_revision"
        return _command(argv, payload, checks=checks, errors=errors)
    if name == "health":
        return _command(_args("health"), checks=[
            "Business health acquires the existing lock and checks identity, policy, snapshot and index.",
            "Catalog discovery itself does not run health."
        ], errors={"writer_busy": "wait_for_writer", "lock_access_denied": "owner_check_access",
                   "lock_unavailable": "owner_check_lock", "writer_reentry": "owner_check_lock",
                   "access_denied": "owner_check_access", "incomplete": "owner_check_index",
                   "unavailable": "follow_returned_next_action"})
    args = [name, _UUID, _SHA]
    checks = ["UUID is canonical lowercase; revision is a lowercase SHA-256 digest.",
              "The business reader rechecks authorization, current revision, lifecycle and disputes."]
    if name == "neighbors":
        checks += ["Returns up to five same-scope, one-hop references with id, revision and via.",
                   "An unavailable seed or incomplete snapshot yields unavailable. Use read to review each reference."]
        return _command(_args(*args), checks=checks, errors=errors)
    errors.update(review_required="review_current_revision", budget_blocked="use_returned_reading_mode")
    if name == "selected-page":
        args += [{"type": "string", "pattern": "^(0|[1-9][0-9]{0,5})$"}]
        checks += ["Offset is a character index, not a UTF-8 byte index; 0 <= offset < body length (at most 500000).",
                   "Continue with returned next_offset and the same id/revision."]
        errors.update(invalid_page="use_returned_cursor", conditions_too_large="owner_review_conditions")
    elif name == "evidence":
        args += [{"type": "string", "pattern": "^[1-9][0-9]{0,5}$"}]
        checks += ["Pages start at 1; each page holds at most one 600-character summary chunk.",
                   "Only available, agent-visible, nonprivate public/shared evidence passing the reader filter is returned.",
                   "Continue with returned next_page; stored evidence count does not establish reader visibility."]
        errors["invalid_page"] = "use_returned_cursor"
    return _command(_args(*args), checks=checks, errors=errors)


def _record_request(operation):
    payload = _object({
        "change_id": _REQUEST_ID, "candidate_revision": _REQUEST_ID,
        "body": _text(500000, True), "meta": _ref("metadata"),
        "id": _UUID, "base_revision": _SHA, "parent_revisions": _array(_SHA),
        "operation": {"const": operation}, "space": dict(_LOGICAL, default="personal"),
        "project": _LOGICAL, "actor_claim": _ref("actor"), "requested_share": {},
    }, ("change_id", "candidate_revision", "body", "meta"))
    if operation == "revise":
        payload["required"].append("id")
        payload["anyOf"] = [
            {"required": ["parent_revisions"], "properties": {"parent_revisions": {"minItems": 1}}},
            {"required": ["base_revision"], "not": {"required": ["parent_revisions"]}},
        ]
    return payload


def _owner_page(name):
    if name == "edit-prepare":
        return _command(_args(name), _object({"id": _UUID, "base_revision": _SHA,
                        "offset": {"type": "integer", "minimum": 0}, "generation": _SHA},
                        ("id", "base_revision")), checks=[
            "Owner-only current, active, undisputed private record; full metadata stays local.",
            "Start at offset 0. Continue with next_offset and the returned generation.",
            "Check document_sha256 and identity on every page; join text before parsing JSON.",
            "Changed generation, permissions, head or hidden dependencies stop preparation."
        ], errors={"stale_base_revision": "review_current_revision", "generation_changed": "prepare_again",
                   "review_required": "review_current_record", "unavailable": "owner_check_authorization"})
    if name == "revise-edit":
        fields = {"change_id": _REQUEST_ID, "candidate_revision": _REQUEST_ID,
                  "id": _UUID, "base_revision": _SHA, "edit_generation": _SHA,
                  "space": _LOGICAL, "project": _LOGICAL, "body": _text(500000, True),
                  "meta": _ref("metadata"), "actor_claim": _ref("actor"), "operation": {"const": "revise"}}
        return _command({"anyOf": [_args("revise", "--edit"),
                        _args("revise", "--edit", "--reviewed", _SHA, "--apply")]},
                        _object(fields, ("change_id", "candidate_revision", "id", "base_revision",
                                         "edit_generation", "space", "project", "body", "meta")),
                        links=("metadata", "actor"), checks=[
            "Use the complete edit-prepare document, retain unmodified metadata, add operation IDs.",
            "Preview reports changed metadata fields and body_changed without writing.",
            "Apply requires the preview request_digest, unchanged generation, head, scope and permissions.",
            "History is retained; reconcile unknown outcomes using status revise with the original IDs."
        ], errors={"review_digest_mismatch": "preview_again", "review_digest_required": "preview_again",
                   "generation_changed": "prepare_again", "stale_base_revision": "review_current_revision",
                   "review_required": "review_current_record", "unavailable": "owner_check_authorization"})
    if name == "revise-body":
        fields = {"change_id": _REQUEST_ID, "candidate_revision": _REQUEST_ID, "id": _UUID,
                  "base_revision": _SHA, "body": _text(500000, True), "actor_claim": _ref("actor"),
                  "operation": {"const": "revise"}}
        return _command({"anyOf": [_args("revise", "--body-only"), _args("revise", "--body-only", "--apply")]},
                        _object(fields, ("change_id", "candidate_revision", "id", "base_revision", "body")),
                        links=("actor",), checks=["Preview by default. Apply rechecks the current active, undisputed head.",
                            "Preserves complete metadata and private scope. Review evidence before changing the body."])
    if name == "probe-import":
        item = _object({"line": {"type": "integer", "minimum": 1, "maximum": 1000},
                        "q": _query()["properties"]["q"], "kind": _enum("alias", "natural", "independent", "follow_up")},
                       ("line", "q", "kind"))
        return _command(_args("verify-import", "--probe"), _object({
            "change_id": _REQUEST_ID, "candidate_revision": _REQUEST_ID, "generation": _SHA,
            "queries": _array(item, 10, 1)}, ("change_id", "generation", "queries")),
            checks=["Use the generation from verify-import. Only personal submit receipts are supported.",
                    "Top-three ranks only. Report exact titles and registered aliases separately from independent queries."])
    if name in ("submit", "revise"):
        return _command(_args(name), _record_request(name), links=("metadata", "actor"), checks=[
            "One JSON object; duplicate fields rejected; operation defaults to the argv command.",
            "candidate_revision is required here; the import-jsonl/verify-import default does not apply.",
            "If supplied, parent_revisions overrides base_revision, including an empty list.",
            "Runtime checks scope, parents, current heads, relations, aliases, extensions and idempotency.",
            "requested_share is passed through; truthiness requests review, never publication."
        ], errors={"invalid_json": "read_command_schema", "duplicate_field": "read_command_schema",
                   "invalid_request_id": "read_command_schema", "invalid_metadata": "read_metadata_schema",
                   "base_revision_required": "review_current_revision",
                   "base_revision_unavailable": "review_current_revision",
                   "idempotency_conflict": "reconcile_original_operation",
                   "storage_unavailable": "owner_check_store"})
    if name == "import-jsonl":
        base = ["import-jsonl", "--change-id", _REQUEST_ID]
        variants = []
        for prefix in (base, base + ["--candidate-revision", _REQUEST_ID]):
            # Only the unpinned form may omit the final --apply.
            variants.append(dict(_args(*prefix, "--apply"), minItems=len(prefix)))
            variants.append(_args(*prefix, "--reviewed", _SHA, "--apply"))
        return _command({"anyOf": variants}, _array(_ref("import-row"), 1000, 1),
                        links=("import-row",), checks=[
            "JSONL on stdin, one UTF-8 object per line. No blank lines or duplicate fields.",
            "The raw byte limit includes BOMs and line endings. The schema describes decoded rows.",
            "candidate_revision defaults to 1. Preview unless --apply is last.",
            "Use --reviewed with the preview request_digest to bind ordered rows and request IDs.",
            "Checks exact duplicates, aliases, relations and required evidence under lock."
        ], errors={"review_digest_mismatch": "preview_again", "batch_limit": "reduce_batch_before_submission", "empty_batch": "read_command_schema",
                   "invalid_row": "read_import_row_schema", "invalid_evidence": "read_import_evidence_schema",
                   "duplicate_record": "review_batch", "existing_record": "review_existing_record",
                   "idempotency_conflict": "reconcile_original_operation"})
    if name == "verify-import":
        payload = _object({
            "change_id": _REQUEST_ID, "candidate_revision": dict(_REQUEST_ID, default="1"),
            "operation": dict(_enum("submit", "revise", "migrate"), default="submit"),
            "space": dict(_LOGICAL, default="personal"),
            "offset": {"type": "integer", "minimum": 0, "maximum": 999, "default": 0},
            "page_size": {"type": "integer", "minimum": 1, "maximum": 25, "default": 20},
            "generation": {"anyOf": [{"type": "null"}, _SHA]},
            "expected_bodies": _ref("expected-bodies"),
        }, ("change_id",))
        return _command(_args(name), payload, links=("expected-bodies",), checks=[
            "Duplicate JSON fields rejected; integers must be Python ints, not bools or floats.",
            "generation may be absent/null only at offset 0; later pages pin the returned generation.",
            "offset must be below receipt length; expected lines must exist in that receipt.",
            "Checks the original acknowledged operation; never resubmits it.",
            "Expected digest is SHA-256 of exact body.encode('utf-8'): no BOM insertion, normalization, stripping or newline changes.",
            "A page checks at most page_size entries and may stop after the two-second soft budget; follow next_offset."
        ], errors={"invalid_page": "read_command_schema", "invalid_generation": "read_command_schema",
                   "invalid_expected_bodies": "read_expected_bodies_schema",
                   "generation_changed": "restart_verification",
                   "not_acknowledged": "reconcile_original_operation",
                   "review_required": "review_verification_anomalies", "unavailable": "owner_check_authorization"})
    if name == "status":
        return _command({"anyOf": [
            _args("status"), _args("status", _enum("submit", "revise"), _REQUEST_ID, _REQUEST_ID)
        ]}, checks=["Bare status reads store status; the four-argument form reconciles the original operation in personal space.",
                    "Owner authorization and a read-only lock are required. Keep the original change ID."],
                        errors={"not_acknowledged": "reconcile_original_operation",
                                "invalid_request_id": "read_command_schema", "unavailable": "owner_check_authorization"})
    if name in ("diagnose", "index"):
        return _command(_args(name), checks=[
            "Existing owner binding and runtime authorization remain required.",
            "Rebuilds the index and writes store artifacts." if name == "index"
            else "Uses the existing store and its read/write lock; does not repair it."
        ], errors={"unavailable": "owner_check_authorization", "writer_busy": "wait_for_writer",
                   "lock_access_denied": "owner_check_access", "lock_unavailable": "owner_check_lock"})
    if name == "metadata":
        strings = _ref("metadata-lists#/$defs/strings")
        ids = _ref("metadata-lists#/$defs/ids")
        props = {
            "title": _text(500, True), "summary": _text(2000, True),
            "kind": dict(_enum("experience", "procedure", "reference", "decision", "project_handoff",
                              "preference", "finding", "learning_state"), default="experience"),
            "topic_id": {"type": "string", "pattern": r"^[a-z][a-z0-9-]{0,63}(?:/[a-z][a-z0-9-]{0,63}){0,7}$",
                         "default": "inbox"},
            "verification": dict(_enum("proposed", "observed", "reproduced", "source_backed"), default="proposed"),
            "lifecycle": dict(_enum("active", "deprecated", "superseded"), default="active"),
            "preconditions": _ref("conditions"), "excluded_conditions": _ref("conditions"),
            "evidence_refs": _ref("evidence"), "extensions": _ref("extensions"),
            "required_extensions": dict(_array({"type": "string", "pattern": "^" + _NAMESPACE + "$"}, 32),
                                        uniqueItems=True),
        }
        for key in ("project_ids", "tags", "question_aliases", "platforms", "aliases", "dispute_refs"):
            props[key] = strings
        for key in ("related_ids", "replacement_ids"):
            props[key] = ids
        # normalize_meta deliberately passes these fields through, including
        # finding/learning_state when a different kind is selected.
        for key in ("component_versions", "tested_scope", "verified_scope", "verification_date",
                    "finding", "learning_state", "preference", "legacy", "source_role", "updated", "updated_at"):
            props[key] = {}
        return _page(_object(props, ("title", "summary")),
                     links=("metadata-lists", "metadata-details", "conditions", "evidence", "extensions"),
                     checks=["Normalized metadata <= 250000 compact UTF-8 JSON bytes, after defaults/normalization.",
                             "Non-proposed verification requires evidence; reproduced requires at least two distinct source_id values.",
                             "metadata-details describes the kind-dependent finding/learning_state checks.",
                             "Passthrough {} fields have no independent parser type/length constraint; JSON and total-byte limits still apply."],
                     errors={"unknown_metadata_field": "read_metadata_schema", "invalid_text": "read_metadata_schema",
                             "evidence_required": "review_evidence", "independent_evidence_required": "review_evidence"})
    if name == "metadata-lists":
        return _page({"$defs": {"strings": _array(_text(500), 100),
                               "ids": _array(_UUID, 100)}},
                     checks=["Lists default to []; related_ids/replacement_ids additionally require visible existing records.",
                             "General string lists need not be unique, printable or nonblank; NUL is rejected."])
    if name == "metadata-details":
        finding = _object({k: {} for k in ("observed", "candidate_cause", "causal_evidence", "fix_result", "counterexamples")})
        learning = _object({k: {} for k in ("discussed", "self_report", "exercise_evidence", "open_questions")})
        return _page({"allOf": [
            {"if": {"properties": {"kind": {"const": "finding"}}, "required": ["kind"]},
             "then": {"properties": {"finding": finding}}},
            {"if": {"properties": {"kind": {"const": "learning_state"}}, "required": ["kind"]},
             "then": {"properties": {"learning_state": learning}}},
        ]}, checks=["Apply to the whole metadata object, together with schema metadata.",
                    "Matching kind defaults its missing object to {}; its values are passthrough.",
                    "For other kinds these two fields are passthrough, as shown in metadata."])
    if name == "conditions":
        return _page(_array(_object({"field": {"type": "string"}, "op": {"type": "string"},
                                    "value": {}, "required": {}, "description": {}}, ("field", "op")), 100),
                     checks=["normalize_meta checks field/op are strings and the allowed keys only.",
                             "No operator enum, field maximum or value/required/description type is imposed here.",
                             "Runtime applicability evaluation is separate."])
    if name == "evidence":
        fields = {"id": _text(200, True), "source_id": _text(200, True), "summary": _text(5000, True)}
        for key in ("required", "available", "agent_visible", "private", "visibility", "sha256"):
            fields[key] = {}
        return _page(_array(_object(fields, ("id", "source_id", "summary"), extra=True), 100),
                     links=("import-evidence",), checks=[
                         "This is single-submit/revise metadata validation; unknown evidence keys are preserved.",
                         "Flags and sha256 are passthrough here. Truthy required with falsy available marks required_evidence_missing.",
                         "The stricter import-jsonl checks are in import-evidence; reader exposure has separate filters."
                     ])
    if name == "import-evidence":
        strict = _object({key: {"type": "boolean"} for key in
                          ("required", "available", "agent_visible", "private")}, extra=True)
        strict["properties"]["sha256"] = {"type": "string", "pattern": "^[a-fA-F0-9]{64}$",
                                         "minLength": 64, "maxLength": 64}
        return _page({"allOf": [_ref("evidence"), _array(strict, 100)]},
                     links=("evidence",), checks=[
                         "Import flags, if present, must be exact booleans; sha256, if present, must be a 64-hex string.",
                         "(source_id,id) pairs must be unique; required=true with available=false is rejected.",
                         "available defaults to true for the required-evidence check; other evidence keys remain allowed."
                     ], errors={"duplicate_evidence": "review_evidence", "invalid_evidence": "read_import_evidence_schema",
                                "missing_evidence": "review_evidence"})
    if name == "actor":
        label = {"anyOf": [{"type": "null"},
                          {"type": "string", "minLength": 1, "maxLength": 120,
                           "pattern": r"\S", "not": {"pattern": r"[\u0000-\u001f\u007f]"}}]}
        return _page({"anyOf": [{"type": "null"}, _object({"client": label, "model": label})]},
                     checks=["Labels undergo public_scan for credential, endpoint and absolute-path patterns.",
                             "Actor claims are display data; authority and actor_id come from the bound service.",
                             "A trusted adapter identity takes precedence; service generates the audit record."],
                     errors={"invalid_actor_claim": "read_actor_schema", "unsafe_actor_label": "sanitize_actor_labels"})
    if name == "extensions":
        review = _object({
            "trigger": dict(_enum("source_update", "component_update", "conflicting_feedback", "manual"),
                            type="string", maxLength=20),
            "note": {"type": "string", "maxLength": 500},
        }, ("trigger",))
        return _page({
            "type": "object", "propertyNames": {"pattern": rf"^(?:{_NAMESPACE}|{_SEGMENT})$"},
            "properties": {"personal.review.v1": review}, "additionalProperties": {},
        }, checks=[
            "Plain finite JSON data only; compact UTF-8 JSON <= 250000 bytes; maximum value-edge depth 16 from extensions at depth 0.",
            "Unknown versioned and legacy simple names are opaque data; they grant no permissions or applicability.",
            "required_extensions: at most 32 distinct versioned names, supported by the trusted registry and present in extensions.",
            "This page describes package builtins only; trusted per-service definitions may add schemas.",
            "Required extension semantics still need a reviewed runtime interpreter."
        ], errors={"invalid_extension": "read_extensions_schema", "unsupported_extension": "owner_review_extensions",
                   "required_extension_missing": "read_extensions_schema",
                   "unsupported_extension_use": "owner_review_extensions"})
    if name == "import-row":
        return _page(_object({
            "body": _text(500000, True), "meta": {"allOf": [
                _ref("metadata"), {"properties": {"evidence_refs": _ref("import-evidence")}}
            ]}, "id": _UUID, "actor_claim": _ref("actor"),
        }, ("body", "meta")), links=("metadata", "import-evidence", "actor"),
                     checks=["These are the only row fields. Request identifiers and operation come from import-jsonl argv.",
                             "Each row is checked against current store state inside the submit lock."])
    if name == "expected-bodies":
        return _page(_array(_object({
            "line": {"type": "integer", "minimum": 1, "maximum": 1000}, "sha256": _SHA,
        }, ("line", "sha256")), 25), checks=[
            "Defaults to []; item count must be <= page_size; line values must be distinct.",
            "offset < line <= offset + page_size and line <= receipt length; line is one-based.",
            "Digest is SHA-256 over the exact stored body UTF-8 bytes, without normalization or newline/BOM changes.",
            "Runtime requires exact integer line values, excluding bool and float."
        ])
    raise KeyError(name)


def _feedback_page(name):
    if name == "summary":
        return _command(_args("summary"), checks=[
            "Reads the bound feedback directory, validates stored cards and aggregates self-reported counts.",
            "This business command accesses runtime files; static discovery does not."
        ], errors={"invalid_request": "owner_check_feedback"})
    trial = dict(_UUID, pattern="^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
                 minLength=36, maxLength=36)
    fields = {
        "trial_id": trial, "mode": _enum("lookup", "read", "focus", "page", "evidence"),
        "model": _enum(None, "gpt-6", "gpt-5", "deepseek-v4", "other"),
        "client": _enum("codex", "dsh", "other"),
        "rating": {"type": "integer", "minimum": 1, "maximum": 5},
        "outcome": _enum("used", "partial", "unused", "unverified"),
        "issue": _enum("none", "miss", "noise", "ranking", "outdated", "conflict", "cost", "scope"),
        "suggest": _enum("none", "alias", "filter", "rerank", "revise", "split", "merge", "shorten", "review"),
    }
    return _command(_args("record"), _object(fields, fields), checks=[
        "All eight fields are required; no free-text fields or extra keys; duplicate JSON fields rejected.",
        "rating is an exact Python int, excluding bool/float; trial_id is a canonical lowercase UUID v4.",
        "The existing card is retained: identical submission is recorded, differing content returns conflict.",
        "Feedback is self-reported, not verified task success."
    ], errors={"invalid_request": "read_record_schema", "conflict": "reconcile_original_feedback"})


def _schema_page(profile, name):
    if name in _STATIC:
        args = _args(name) if name != "schema" else _args("schema", {"enum": _names(profile)})
        page = _command(args, errors={"unsupported_command": "read_capabilities",
                                      "invalid_arguments": "read_capabilities"})
        page["runtime_validation"] = "not_performed"
        page["semantic_checks"] = ["Static package description only; no stdin, root, lock, network or runtime-file access."]
    elif profile.endswith("reader"):
        page = _reader_page(name, profile)
    elif profile == "owner":
        page = _owner_page(name)
    else:
        page = _feedback_page(name)
    page = deepcopy(page)
    page["input_schema"] = {"$schema": _DRAFT, "$id": _PREFIX + name, **page["input_schema"]}
    if name in _commands(profile):
        page["invocation"] = _commands(profile)[name]
        templates = {
            "lookup": {"q": "<QUESTION>"},
            "lookup-timing": {"q": "<QUESTION>"},
            "focus": {"q": "<ORIGINAL_QUESTION>", "need": ["<TERM>"]},
            "submit": {"change_id": "<CHANGE_ID>", "candidate_revision": "<CANDIDATE_REVISION>",
                       "body": "<AUTHORIZED_BODY>", "meta": {"title": "<TITLE>", "summary": "<SUMMARY>"}},
            "revise": {"change_id": "<CHANGE_ID>", "candidate_revision": "<CANDIDATE_REVISION>",
                       "id": "<ID>", "base_revision": "<CURRENT_REVISION>",
                       "body": "<AUTHORIZED_BODY>", "meta": {"title": "<TITLE>", "summary": "<SUMMARY>"}},
            "import-jsonl": {"body": "<AUTHORIZED_BODY>", "meta": {"title": "<TITLE>", "summary": "<SUMMARY>"}},
            "verify-import": {"change_id": "<ORIGINAL_CHANGE_ID>"},
            "edit-prepare": {"id": "<ID>", "base_revision": "<CURRENT_REVISION>", "offset": 0},
            "record": {"trial_id": "<RETURNED_TRIAL_ID>", "mode": "<ACTUAL_MODE>", "model": "<ACTUAL_MODEL>",
                       "client": "<ACTUAL_CLIENT>", "rating": "<ACTUAL_RATING>", "outcome": "<ACTUAL_OUTCOME>",
                       "issue": "<ACTUAL_ISSUE>", "suggest": "<ACTUAL_SUGGESTION>"},
        }
        if name in templates:
            page["stdin_template"] = templates[name]
            page["template_format"] = "one_jsonl_row" if name == "import-jsonl" else "json_object"
            page["template_note"] = "Replace every placeholder with authorized actual input; do not submit placeholders."
    page["schema_links"] = {key: ["schema", key] for key in page.pop("related_schemas")}
    return page


def _base(state, profile=None):
    value = {"state": state, "static": True, "scope": "package",
             "runtime_access": "not_checked"}
    if profile in _BUSINESS:
        value["role"] = "reader" if profile in ("basic-reader", "trial-reader") else profile
        value["profile"] = profile
    return value


def _error(code, profile=None):
    messages = {
        "unsupported_command": "Unsupported command for this role. Read capabilities.",
        "invalid_arguments": "Invalid arguments. Read capabilities and the command schema.",
        "budget_blocked": "Static response exceeds the response budget. Read capabilities.",
    }
    return dict(_base(code, profile), message=messages[code], next_action="read_capabilities")


def _bounded(value, profile):
    # Also covers default json.dumps spacing/ASCII escapes, not just compact
    # UTF-8 JSON. Arbitrary pretty printing is outside the launcher contract.
    try:
        wire = json.dumps(value, ensure_ascii=True, allow_nan=False).encode("ascii")
        # Reject lone surrogates even though ensure_ascii can escape them.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return _error("invalid_arguments", profile)
    return value if len(wire) + 1 <= _LIMIT else _error("budget_blocked", profile)


def describe(argv, profile, release, package_sha256) -> dict | None:
    """Return static discovery/error data, or None for an existing business route.

    profile is exactly basic-reader/trial-reader/owner/feedback. release and
    package_sha256 are supplied by the verified launcher, never discovered here.
    Only static argv is validated here; existing business parsers retain their
    own validation and error envelopes. No unknown argv or schema name is echoed.
    Every returned response fits 4096 bytes as compact UTF-8 JSON including LF.
    """
    if type(profile) is not str or profile not in _BUSINESS:
        return _error("invalid_arguments")
    if type(argv) not in (list, tuple) or any(type(arg) is not str for arg in argv):
        return _error("invalid_arguments", profile)
    if not argv:
        return None if profile.endswith("reader") else _error("invalid_arguments", profile)
    command = argv[0]
    # lookup is a catalog name for [], never a new argv alias.
    if command in _BUSINESS[profile] and command != "lookup":
        return None
    if command not in _STATIC:
        return _error("unsupported_command", profile)
    if (command in ("version", "capabilities") and len(argv) != 1) or (
            command == "schema" and len(argv) != 2):
        return _error("invalid_arguments", profile)
    if command == "version":
        if (type(release) is not str or not release or type(package_sha256) is not str
                or re.fullmatch(r"[a-f0-9]{64}", package_sha256) is None):
            return _error("invalid_arguments", profile)
        value = dict(_base("ready", profile), release=release, package_sha256=package_sha256,
                     catalog_version=1, contract_version=1, schema_version=3,
                     audit_schema="knowledge-revision-description/1")
        if profile == "trial-reader":
            value.update(role="reader", profile=profile, automatic_models=False,
                         features=["lookup", "read", "selected-page", "evidence", "focus", "health", "neighbors", "lookup-timing"])
    elif command == "capabilities":
        value = dict(_base("capabilities", profile), commands=_commands(profile), schemas=_names(profile),
                     budgets={"static_response_utf8_bytes": _LIMIT,
                              "business_response_utf8_bytes": None if profile == "owner" else _LIMIT,
                              "byte_accounting": "Raw input; JSON response including final LF."},
                     schema_entry=["schema", "<NAME>"],
                     schema_semantics="Parser shapes plus documented runtime checks; local refs, no URI fetch.",
                     error_actions="Catalog hints only; business commands keep their existing error envelopes.")
        if profile != "feedback":
            value["original_document_binding"] = "unsupported"
    else:
        name = argv[1]
        if name not in _names(profile):
            return _error("unsupported_command", profile)
        value = dict(_base("schema", profile), name=name, **_schema_page(profile, name))
    return _bounded(value, profile)
