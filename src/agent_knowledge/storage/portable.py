"""Bounded, append-only portability; imported knowledge never supplies trust.

Recovery manifests authenticate bytes against a declared checkpoint, not a
principal. All restored material remains evidence until current trust is supplied
by a separately reviewed activation path. There is deliberately no such path here.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import stat
import uuid

from agent_knowledge.storage.safeio import (KBError, canonical, check_local, digest, new_root,
                     read_bytes, safe_path, write_new)
from agent_knowledge.storage.store import DEFAULT_BYTE_LIMIT, DEFAULT_FILE_LIMIT, MAX_BATCH

FORMAT_VERSION = 1
MIGRATION_VERSION = 1
MAX_FILES = 10000
MAX_BYTES = 64 * 1024 * 1024
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_ENTRIES = 2000
MAX_DEPTH = 16
# Each recovery stage adds exactly one bounded metadata file. Tree exports
# and legacy input retain their independent, smaller limits.
STORE_LIMITS = (DEFAULT_FILE_LIMIT, DEFAULT_BYTE_LIMIT)
PACKAGE_LIMITS = (DEFAULT_FILE_LIMIT + 1, DEFAULT_BYTE_LIMIT + MAX_FILE_BYTES)
RESTORE_LIMITS = (DEFAULT_FILE_LIMIT + 2, DEFAULT_BYTE_LIMIT + 2 * MAX_FILE_BYTES)
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_INITIAL = {"identity.json", "policy.json", "ready.json", "writer.lock"}
_ZERO = "0" * 64


def _fail(detail="invalid portability data"):
    raise KBError("integrity_error", detail)


def _bounded_value(value):
    pending, count = [(value, 0)], 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if depth > 32 or count > 200000:
            raise KBError("size_limit")
        if isinstance(item, (dict, list)) and count + len(pending) + len(item) > 200000:
            raise KBError("size_limit")
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                _fail()
            pending.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            pending.extend((v, depth + 1) for v in item)


def _json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                _fail("duplicate JSON key")
            result[key] = value
        return result

    try:
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=pairs,
                           parse_constant=lambda _: _fail("nonfinite JSON value"))
        _bounded_value(value)
        return value
    except (UnicodeError, ValueError, TypeError, RecursionError):
        _fail("invalid JSON")


def _encoded(value):
    _bounded_value(value)
    try:
        data = canonical(value)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        _fail("invalid JSON value")
    if len(data) > MAX_FILE_BYTES:
        raise KBError("size_limit")
    return data


def _path(root, relative):
    path = safe_path(root, relative)
    if len(relative.split("/")) > MAX_DEPTH:
        raise KBError("size_limit")
    return path


def _paths(root, names):
    """Reject file/directory and case aliases even on case-sensitive hosts."""
    seen, components = set(), {}
    for name in names:
        _path(root, name)
        folded = name.casefold()
        if folded in seen:
            _fail("colliding paths")
        seen.add(folded)
        parts = name.split("/")
        for end in range(1, len(parts) + 1):
            prefix = "/".join(parts[:end])
            key = prefix.casefold()
            if key in components and components[key] != prefix:
                _fail("colliding path components")
            components[key] = prefix
    for name in seen:
        parts = name.split("/")
        if any("/".join(parts[:end]) in seen for end in range(1, len(parts))):
            _fail("file and directory collision")


def _record(path, data):
    return {"path": path, "size": len(data), "sha256": digest(data)}


def _budget(files, limits=(MAX_FILES, MAX_BYTES)):
    count, size = limits
    if len(files) > count or sum(len(data) for data in files.values()) > size:
        raise KBError("size_limit")
    if any(len(data) > MAX_FILE_BYTES for data in files.values()):
        raise KBError("size_limit")


def _collect(root, *, limits=STORE_LIMITS, lock_bytes=None, allowed=None, allowed_dirs=None):
    """Enumerate with limits before reading; never follow source links.

    A Windows byte-range lock prevents rereading writer.lock via a second handle.
    Its immutable one-byte initialization is checked before/after holding the lock.
    """
    root = check_local(Path(root))
    count, size = limits
    files, pending, nodes, total = {}, [""], 0, 0
    while pending:
        prefix = pending.pop()
        directory = root if not prefix else _path(root, prefix)
        with os.scandir(directory) as children:
            for child in children:
                nodes += 1
                if nodes > count * 3:
                    raise KBError("size_limit")
                relative = prefix + "/" + child.name if prefix else child.name
                path = _path(root, relative)
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    if allowed_dirs is not None and relative not in allowed_dirs:
                        _fail("unrecognized inventory directory")
                    pending.append(relative)
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise KBError("unsafe_path")
                if allowed is not None and not allowed(relative):
                    _fail("unrecognized store file")
                if len(files) >= count or info.st_size > MAX_FILE_BYTES:
                    raise KBError("size_limit")
                total += info.st_size
                if total > size:
                    raise KBError("size_limit")
                if lock_bytes is not None and relative == "writer.lock":
                    data = lock_bytes
                    if info.st_size != len(data):
                        _fail("lock initialization changed")
                else:
                    data = read_bytes(root, relative, MAX_FILE_BYTES)
                files[relative] = data
    _paths(root, files)
    _budget(files, limits)
    return files


def _disjoint(source, target):
    source = check_local(Path(source))
    target = check_local(Path(target), must_exist=False)
    if target == source or target.is_relative_to(source) or source.is_relative_to(target):
        raise KBError("unsafe_path", "source and target must be disjoint")
    return source, target


def _publish(target, files, manifest):
    """Preflight everything, then publish the manifest last; failures are retained."""
    target = check_local(Path(target), must_exist=False)
    parent = check_local(target.parent)
    _paths(parent, files)
    manifest_data = _encoded(manifest)
    recovery = manifest["type"] == "recovery"
    if not recovery and len(manifest_data) > MAX_MANIFEST_BYTES:
        raise KBError("size_limit")
    if "manifest.json" in files:
        _fail()
    _budget({**files, "manifest.json": manifest_data},
            PACKAGE_LIMITS if recovery else (MAX_FILES, MAX_BYTES))
    _output_paths(target, [*files, "manifest.json"])
    root = new_root(target)
    for path, data in sorted(files.items()):
        write_new(root, path, data)
    write_new(root, "manifest.json", manifest_data)
    return root


def _output_paths(target, names):
    _path(target.parent, target.name)
    _paths(target.parent, names)
    # Portable output must also work on Windows without changing its long-path
    # policy. Reject the full plan before a directory or partial file is created.
    if os.name == "nt" and any(len(str(target / name)) >= 260 for name in names):
        raise KBError("unsafe_path", "target path exceeds portable Windows limit")


def _schema2(value):
    if not isinstance(value, dict):
        _fail("schema 2 object required")
    versions = [value[key] for key in ("schema", "schema_version") if key in value]
    if not versions or any(type(v) is not int or v != 2 for v in versions):
        _fail("schema 2 required")


def _declared_digest(row, names, data):
    for key in names:
        if key in row and row[key] != digest(data):
            _fail("legacy digest mismatch")


def migrate_v2(source: Path, namespace: str) -> dict:
    """Read only the index and listed Markdown/JSON pairs; never import policy."""
    source = check_local(Path(source))
    if not isinstance(namespace, str) or not namespace.strip() or len(namespace) > 512:
        raise KBError("invalid_namespace")
    try:
        repository = uuid.UUID(namespace)
    except ValueError:
        repository = uuid.uuid5(uuid.NAMESPACE_URL, namespace)
    index_data = read_bytes(source, "INDEX.json", MAX_MANIFEST_BYTES)
    index = _json(index_data)
    _schema2(index)
    rows = index.get("entries")
    if not isinstance(rows, list):
        _fail("bounded entries list required")
    if len(rows) > MAX_BATCH:
        raise KBError("batch_limit", f"migration accepts at most {MAX_BATCH} entries")
    names, old_ids, pairs = ["INDEX.json"], set(), []
    for row in rows:
        if not isinstance(row, dict):
            _fail()
        old_id, body_path = row.get("id"), row.get("path")
        if not isinstance(old_id, str) or not old_id or len(old_id) > 220 or old_id in old_ids:
            _fail("invalid or duplicate legacy ID")
        old_ids.add(old_id)
        if not isinstance(body_path, str) or not body_path.startswith("knowledge/") or not body_path.endswith(".md"):
            raise KBError("unsafe_path")
        metadata_path = body_path[:-3] + ".json"
        for key in ("meta_path", "metadata_path"):
            if key in row and row[key] != metadata_path:
                _fail("legacy metadata pair mismatch")
        names.extend([body_path, metadata_path])
        pairs.append((old_id, row, body_path, metadata_path))
    _paths(source, names)
    files, entries = {"INDEX.json": index_data}, []
    mapping = {old: str(uuid.uuid5(repository, old)) for old in sorted(old_ids)}
    for old_id, row, body_path, metadata_path in sorted(pairs):
        body_data = read_bytes(source, body_path, MAX_FILE_BYTES)
        metadata_data = read_bytes(source, metadata_path, MAX_FILE_BYTES)
        files.update({body_path: body_data, metadata_path: metadata_data})
        _budget(files)
        legacy = _json(metadata_data)
        _schema2(legacy)
        if legacy.get("id") != old_id:
            _fail("legacy ID mismatch")
        _declared_digest(row, ("sha256", "content_sha256", "content_digest", "body_sha256"), body_data)
        _declared_digest(row, ("metadata_sha256", "meta_sha256"), metadata_data)
        _declared_digest(legacy, ("content_sha256", "content_digest", "body_sha256"), body_data)
        try:
            body = body_data.decode("utf-8")
        except UnicodeError:
            _fail("invalid Markdown encoding")
        new_id = mapping[old_id]
        kind = legacy.get("kind", legacy.get("type", "experience"))
        state = legacy.get("status", "proposed")
        verification = legacy.get("verification", state)
        verification = {"verified": "observed", "deprecated": "proposed"}.get(verification, verification)
        if verification not in {"proposed", "observed", "reproduced", "source_backed"}:
            verification = "proposed"
        meta = {key: copy.deepcopy(legacy[key]) for key in (
            "title", "summary", "tags", "platforms", "project_ids", "question_aliases",
            "preconditions", "excluded_conditions", "evidence_refs", "related_ids",
            "replacement_ids", "tested_scope", "verified_scope", "component_versions",
            "verification_date", "updated_at") if key in legacy}
        meta.update({"kind": "decision" if kind == "policy" else kind,
                     "topic_id": legacy.get("topic_id", body_path[len("knowledge/"):].rsplit("/", 1)[0]),
                     "verification": verification,
                     "lifecycle": "deprecated" if state == "deprecated" else legacy.get("lifecycle", "active"),
                     "aliases": [old_id]})
        # Platform labels and a past 'verified' label do not establish assumptions.
        if not meta.get("preconditions"):
            meta["preconditions"] = [{"field": "legacy_assumptions", "op": "unknown", "value": True}]
        for key in ("excluded_conditions", "evidence_refs", "project_ids", "tags", "question_aliases",
                    "platforms", "related_ids", "replacement_ids"):
            meta.setdefault(key, [])
        for field in ("related_ids", "replacement_ids"):
            refs = meta[field]
            if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
                raise KBError("invalid_relation")
            # External UUIDs must already resolve in the authorized destination.
            meta[field] = [mapping.get(ref, ref) for ref in refs]
        provenance = {"id": old_id, "metadata": legacy, "index_entry": row,
                      "body_path": body_path, "metadata_path": metadata_path,
                      "body_sha256": digest(body_data), "metadata_sha256": digest(metadata_data),
                      "migration_version": MIGRATION_VERSION}
        meta["legacy"] = copy.deepcopy(provenance)
        if verification == "observed" and not meta["evidence_refs"]:
            meta["evidence_refs"] = [{
                "id": "legacy-declaration", "source_id": "legacy-" + digest(metadata_data),
                "summary": "Historical verification declaration retained from schema 2 metadata; no new experiment.",
                "required": True, "available": True, "source_kind": "historical_declaration",
                "scope": {"legacy_id": old_id, "metadata_sha256": digest(metadata_data)}}]
            meta["preconditions"].append({"field": "legacy_verification_scope", "op": "unknown", "value": True})
        entries.append({"id": new_id, "body": body, "meta": meta, "legacy": provenance})
    # A concurrent edit must not quietly produce a mixed source snapshot.
    for path, data in files.items():
        if read_bytes(source, path, MAX_FILE_BYTES) != data:
            _fail("migration source changed")
    records = [_record(path, data) for path, data in sorted(files.items())]
    return {"entries": entries, "mapping": mapping, "source_digest": digest(canonical(records)),
            "source_files": records, "legacy_index": index, "namespace": str(repository),
            "migration_version": MIGRATION_VERSION}


def export_tree(entries: list[dict], target: Path) -> dict:
    """Generate deterministic indexes and one leaf per authorized ID/revision."""
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise KBError("size_limit")
    target = check_local(Path(target), must_exist=False)
    files, children, identities = {}, {"knowledge": {}}, set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("meta"), dict):
            _fail("invalid entry")
        entry = _json(_encoded(entry))
        try:
            entry_id = str(uuid.UUID(entry["id"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            _fail("invalid entry ID")
        body, meta = entry.get("body"), entry["meta"]
        if not isinstance(body, str):
            _fail("invalid body")
        revision = entry.get("revision", digest(_encoded(entry)))
        if not isinstance(revision, str) or not _SHA.fullmatch(revision):
            _fail("invalid revision")
        if (entry_id, revision) in identities:
            _fail("duplicate revision")
        identities.add((entry_id, revision))
        topic = meta.get("topic_id", "uncategorized")
        if not isinstance(topic, str) or not topic or len(topic) > 512:
            _fail("invalid topic")
        logical_parts = topic.split("/")
        if len(logical_parts) > 8 or any(not part or part in (".", "..") for part in logical_parts):
            raise KBError("unsafe_path")
        directory = "knowledge"
        for level, label in enumerate(logical_parts):
            logical_id = "/".join(logical_parts[:level + 1])
            physical = "t-" + digest(logical_id.encode("utf-8"))[:8]
            child = {"type": "category_index", "path": physical, "topic_id": logical_id, "title": label}
            prior = children[directory].get(physical)
            if prior is not None and prior != child:
                _fail("category hash collision")
            children[directory][physical] = child
            directory += "/" + physical
            children.setdefault(directory, {})
        leaf = "e-" + digest(canonical([entry_id, revision]))[:24]
        if leaf in children[directory]:
            _fail("leaf hash collision")
        children[directory][leaf] = {
            "type": "leaf", "path": leaf, "id": entry_id, "revision": revision,
            "title": meta.get("title", ""), "summary": meta.get("summary", "")}
        directory += "/" + leaf
        body_data = body.encode("utf-8")
        files[directory + "/content.md"] = body_data
        metadata = {key: value for key, value in entry.items() if key != "body"}
        metadata.update({"type": "leaf", "schema_version": 3, "id": entry_id,
                         "revision": revision, "content_digest": digest(body_data)})
        files[directory + "/meta.json"] = _encoded(metadata)
        _budget(files)
    for directory, rows in sorted(children.items()):
        files[directory + "/index.json"] = _encoded({"type": "category_index", "generated": True,
            "children": [rows[key] for key in sorted(rows)]})
    files["index.json"] = _encoded({"type": "category_index", "generated": True,
        "children": [{"type": "category_index", "path": "knowledge", "title": "Knowledge"}]})
    manifest = {"format": FORMAT_VERSION, "type": "tree-export", "entry_count": len(entries),
                "files": [_record(path, data) for path, data in sorted(files.items())]}
    root = _publish(target, files, manifest)
    return {"target": str(root), "manifest": manifest, "manifest_digest": digest(canonical(manifest))}


def _store_path(relative):
    if relative in _INITIAL:
        return True
    return bool(re.fullmatch(r"(?:objects/[A-Za-z0-9._-]+\.bin|(?:commits|manifests)/[A-Za-z0-9._-]+\.json)", relative))


def _reference(ref, files, required, prefix):
    if (not isinstance(ref, dict) or set(ref) != {"path", "size", "sha256"}
            or not isinstance(ref.get("path"), str) or not ref["path"].startswith(prefix)
            or type(ref.get("size")) is not int or not 0 <= ref["size"] <= MAX_FILE_BYTES
            or not isinstance(ref.get("sha256"), str) or not _SHA.fullmatch(ref["sha256"])):
        _fail("invalid required reference")
    data = files.get(ref["path"])
    if data is None or len(data) != ref["size"] or digest(data) != ref["sha256"]:
        _fail("required object missing or corrupt")
    required.add(ref["path"])
    return data


def _required_evidence(event, files, required):
    # Service evidence is normally an inline logical summary. An explicit physical
    # reference, when present, is part of the closure, never fetched from a network.
    pending = [event]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            for key, child in value.items():
                if key == "evidence_refs":
                    if not isinstance(child, list):
                        _fail("invalid evidence references")
                    for evidence in child:
                        if not isinstance(evidence, dict):
                            _fail("invalid evidence reference")
                        if evidence.get("required", False) is not True:
                            continue
                        if evidence.get("available", True) is not True or evidence.get("missing", False) is not False:
                            _fail("required evidence unavailable")
                        if "object_ref" in evidence:
                            _reference(evidence["object_ref"], files, required, "objects/")
                        elif "path" in evidence:
                            _reference({key: evidence.get(key) for key in ("path", "size", "sha256")},
                                       files, required, "objects/")
                        elif not all(isinstance(evidence.get(field), str) and evidence[field].strip()
                                     for field in ("id", "source_id", "summary")):
                            _fail("required evidence summary missing")
                # Historical schema-2 metadata is evidence, not a live reference map.
                elif key != "legacy":
                    pending.append(child)


def _checkpoint(files):
    """Verify format-1 Store initialization and complete committed reference closure.

    This parser intentionally never constructs Store on a copied physical root.
    It checks the same immutable chain while leaving policy entirely inert.
    """
    if not _INITIAL.issubset(files):
        _fail("missing initialization")
    identity, policy, ready = (_json(files[name]) for name in ("identity.json", "policy.json", "ready.json"))
    if (not isinstance(identity, dict) or identity.get("format") != 1
            or identity.get("mode") != "local" or identity.get("network_enabled") is not False
            or not isinstance(identity.get("physical"), dict) or not isinstance(policy, dict)
            or not isinstance(ready, dict)
            or ready.get("identity_digest") != digest(files["identity.json"])
            or ready.get("policy_digest") != digest(files["policy.json"])
            or files["writer.lock"] != b"0"):
        _fail("invalid initialization")
    try:
        if str(uuid.UUID(identity["storage_id"])) != identity["storage_id"]:
            _fail("invalid storage identity")
    except (ValueError, TypeError, KeyError, AttributeError):
        _fail("invalid storage identity")
    required, events, incomplete = set(_INITIAL), [], []
    for path, data in sorted(files.items()):
        if not path.startswith("commits/"):
            continue
        try:
            marker = _json(data)
            payload = marker["payload"]
            encoded = canonical(payload)
            if (set(payload) != {"format", "sequence", "previous", "manifest"}
                    or payload["format"] != 1 or marker["length"] != len(encoded)
                    or marker["digest"] != digest(encoded)):
                raise ValueError()
        except (KBError, TypeError, KeyError, ValueError):
            incomplete.append(path.split("/")[-1])
            continue
        if (type(payload["sequence"]) is not int or payload["sequence"] < 1
                or not isinstance(payload["previous"], str) or not _SHA.fullmatch(payload["previous"])):
            _fail("invalid committed sequence")
        required.add(path)
        transaction = _json(_reference(payload["manifest"], files, required, "manifests/"))
        if (not isinstance(transaction, dict) or transaction.get("format") != 1
                or transaction.get("sequence") != payload["sequence"]
                or transaction.get("previous") != payload["previous"]):
            _fail("invalid transaction manifest")
        event = _json(_reference(transaction.get("event"), files, required, "objects/"))
        refs = transaction.get("objects", {})
        if not isinstance(event, dict) or "_objects" in event or not isinstance(refs, dict):
            _fail("invalid transaction event")
        for ref in refs.values():
            _reference(ref, files, required, "objects/")
        _required_evidence(event, files, required)
        event["_objects"] = refs
        events.append({"event": event, "commit": marker["digest"], "sequence": payload["sequence"],
                       "previous": payload["previous"]})
    head, sequence = _ZERO, 0
    events.sort(key=lambda row: row["sequence"])
    for row in events:
        if row["sequence"] != sequence + 1 or row["previous"] != head:
            _fail("nonlinear committed chain")
        head, sequence = row["commit"], row["sequence"]
    return {"generation": head, "sequence": sequence, "events": events,
            "incomplete": sorted(incomplete), "required": sorted(required), "storage_id": identity["storage_id"]}


def export_recovery(source: Path, target: Path, *, context=None) -> dict:
    """Copy a verified checkpoint under the Store writer lock into a NEW package."""
    from agent_knowledge.storage.store import Store
    from agent_knowledge.records.service import Service

    source, target = _disjoint(source, target)
    # Preflight bounds and names before Store.snapshot enumerates committed files.
    layout = {"objects", "commits", "manifests"}
    lock_bytes = _collect(source, allowed=_store_path, allowed_dirs=layout).get("writer.lock")
    if lock_bytes != b"0":
        _fail("invalid lock initialization")
    store = Store(source)
    with store.locked():
        files = _collect(source, lock_bytes=lock_bytes, allowed=_store_path, allowed_dirs=layout)
        snapshot = store.snapshot()
        checked = _checkpoint(files)
        # Recheck current authority under the SAME lock as the exported snapshot.
        # A receipt intent or an earlier authorization is not an export permit.
        service = Service(store, context)
        try:
            state = service._state(snapshot)
            service._authorize_full_export(state)
        except (KeyError, TypeError):
            raise KBError("unavailable", "recovery scope cannot be established") from None
        for key in ("generation", "sequence", "events", "incomplete"):
            if checked[key] != snapshot[key]:
                _fail("snapshot mismatch")
        manifest = {"format": FORMAT_VERSION, "type": "recovery", "backup_type": "same-host-copy",
                    "storage_id": checked["storage_id"],
                    "checkpoint": {key: checked[key] for key in ("generation", "sequence", "incomplete")},
                    "activation": "requires_current_trust", "historical_permissions": "evidence_only",
                    "required": ["store/" + path for path in checked["required"]],
                    "files": [_record("store/" + path, data) for path, data in sorted(files.items())]}
        root = _publish(target, {"store/" + path: data for path, data in files.items()}, manifest)
        # Detect non-cooperating source writers while retaining the partial package.
        if _collect(source, lock_bytes=lock_bytes, allowed=_store_path, allowed_dirs=layout) != files:
            _fail("snapshot source changed")
    if read_bytes(source, "writer.lock", 2) != lock_bytes:
        _fail("lock initialization changed")
    verified = verify_recovery(root)
    return {**verified, "target": str(root)}


def _verified_package(package, *, quarantine=False):
    package = check_local(Path(package))
    raw = read_bytes(package, "manifest.json", MAX_FILE_BYTES)
    manifest = _json(raw)
    fields = {"format", "type", "backup_type", "storage_id", "checkpoint", "activation",
              "historical_permissions", "required", "files"}
    if (not isinstance(manifest, dict) or set(manifest) != fields
            or manifest.get("format") != FORMAT_VERSION or manifest.get("type") != "recovery"
            or manifest.get("backup_type") != "same-host-copy"
            or manifest.get("activation") != "requires_current_trust"
            or manifest.get("historical_permissions") != "evidence_only"):
        _fail("unsupported recovery manifest")
    rows, required = manifest["files"], manifest["required"]
    if (not isinstance(rows, list) or len(rows) > DEFAULT_FILE_LIMIT
            or not isinstance(required, list) or len(required) > DEFAULT_FILE_LIMIT):
        raise KBError("size_limit")
    records, total = {}, 0
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"path", "size", "sha256"}
                or not isinstance(row["path"], str) or not row["path"].startswith("store/")
                or not _store_path(row["path"][len("store/"):])
                or type(row["size"]) is not int or not 0 <= row["size"] <= MAX_FILE_BYTES
                or not isinstance(row["sha256"], str) or not _SHA.fullmatch(row["sha256"])):
            _fail("invalid recovery file record")
        if row["path"] in records:
            _fail("duplicate recovery file")
        records[row["path"]] = row
        total += row["size"]
        if total > DEFAULT_BYTE_LIMIT:
            raise KBError("size_limit")
    _paths(package, records)
    _paths(package, required)
    if not set(required).issubset(records):
        _fail("required manifest reference absent")
    expected = set(records) | {"manifest.json"}
    if quarantine:
        expected.add("restore.json")
    directories = {"/".join(path.split("/")[:end]) for path in expected
                   for end in range(1, len(path.split("/")))}
    files = _collect(package, limits=RESTORE_LIMITS if quarantine else PACKAGE_LIMITS,
                     allowed=lambda path: path in expected, allowed_dirs=directories)
    if set(files) != expected or files["manifest.json"] != raw:
        _fail("recovery inventory mismatch")
    for path, row in records.items():
        if _record(path, files[path]) != row:
            _fail("recovery file hash mismatch")
    if quarantine:
        notice = {"format": FORMAT_VERSION, "activation": "requires_current_trust",
                  "historical_permissions": "evidence_only", "storage_id": manifest["storage_id"],
                  "checkpoint": manifest["checkpoint"], "manifest_digest": digest(raw)}
        if _json(files["restore.json"]) != notice:
            _fail("restore notice mismatch")
    copied = {path[len("store/"):]: data for path, data in files.items() if path.startswith("store/")}
    checkpoint = _checkpoint(copied)
    if (manifest["storage_id"] != checkpoint["storage_id"]
            or manifest["checkpoint"] != {key: checkpoint[key] for key in ("generation", "sequence", "incomplete")}
            or set(required) != {"store/" + path for path in checkpoint["required"]}):
        _fail("required checkpoint closure mismatch")
    return manifest, files


def verify_recovery(package: Path) -> dict:
    """Verify all bytes, initialization, checkpoint closure and bounded inventory."""
    manifest, files = _verified_package(package)
    return {"verified": True, "backup_type": "same-host-copy", "storage_id": manifest["storage_id"],
            "checkpoint": manifest["checkpoint"], "file_count": len(files),
            "manifest_digest": digest(files["manifest.json"]), "activation": "requires_current_trust"}


def verify_restored(target: Path) -> dict:
    """Read the quarantined copy and its notice without loading active trust."""
    target = check_local(Path(target))
    manifest, files = _verified_package(target / "quarantine", quarantine=True)
    return {"verified": True, "scope": "quarantined-copy", "backup_type": "same-host-copy",
            "storage_id": manifest["storage_id"], "checkpoint": manifest["checkpoint"],
            "file_count": len(files), "manifest_digest": digest(files["manifest.json"]),
            "activation": "requires_current_trust", "historical_permissions": "evidence_only",
            "activated": False, "writes": 0}


def restore_recovery(package: Path, target: Path) -> dict:
    """Retain a verified package under a NEW target/quarantine; never activate it."""
    package, target = _disjoint(package, target)
    manifest, files = _verified_package(package)
    output = {"quarantine/" + path: data for path, data in files.items()}
    notice = {"format": FORMAT_VERSION, "activation": "requires_current_trust",
              "historical_permissions": "evidence_only", "storage_id": manifest["storage_id"],
              "checkpoint": manifest["checkpoint"], "manifest_digest": digest(files["manifest.json"])}
    output["quarantine/restore.json"] = _encoded(notice)
    _output_paths(target, output)
    _budget(output, RESTORE_LIMITS)
    root = new_root(target)
    for path, data in sorted(output.items()):
        write_new(root, path, data)
    restored = _collect(root, limits=RESTORE_LIMITS)
    if restored != output:
        _fail("quarantine readback mismatch")
    return {**notice, "target": str(root), "quarantine": str(root / "quarantine"), "verified": True}
