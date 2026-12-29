"""Single-node data service. Trusted caller binding is supplied by the adapter."""
from __future__ import annotations

from dataclasses import dataclass
from collections import OrderedDict
import copy
from datetime import datetime, timezone
import json
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.storage.store import MAX_BATCH, Store, ZERO
from agent_knowledge.records.model import CONTRACT_VERSION, SCHEMA_VERSION, logical_name, valid_id, request_id, normalize_meta, revision_for, public_scan


def _validate_profile(profile):
    required = {"projects", "spaces", "read_shared", "write", "feedback", "export", "models", "active"}
    if not isinstance(profile, dict) or set(profile) - {"review"} != required:
        raise KBError("invalid_policy")
    for field in ("read_shared", "write", "feedback", "export", "active", "review"):
        if field in profile and type(profile[field]) is not bool:
            raise KBError("invalid_policy")
    for field in ("projects", "spaces", "models"):
        values = profile[field]
        if not isinstance(values, list) or len(values) > 1000:
            raise KBError("invalid_policy")
        for name in values:
            try:
                logical_name(name)
            except KBError:
                raise KBError("invalid_policy") from None


@dataclass(frozen=True)
class Context:
    caller: str
    model: str = "local"


class Service:
    def __init__(self, store: Store, context: Context | None = None, *, clock=None,
                 actor_identity=None, extension_registry=None):
        self.store = store
        self.context = context or Context(store.initial_policy["owner"])
        from agent_knowledge.records.metadata_extensions import ExtensionRegistry
        self.extension_registry = extension_registry or ExtensionRegistry()
        self.actor_identity = copy.deepcopy(actor_identity)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._verified_cache = OrderedDict()
        self._cache_bytes = 0

    def _cached_value(self, key, loader):
        if key in self._verified_cache:
            value, size = self._verified_cache[key]
            self._verified_cache.move_to_end(key)
            return value
        value = loader()
        size = len(canonical(value))
        limit = 32 * 1024 * 1024
        if size <= limit:
            while self._verified_cache and self._cache_bytes + size > limit:
                _, (_, old_size) = self._verified_cache.popitem(last=False)
                self._cache_bytes -= old_size
            self._verified_cache[key] = (value, size)
            self._cache_bytes += size
        return value

    def _entry(self, stored, ref):
        def load():
            entry = copy.deepcopy(stored)
            entry["body"] = self.store.get_object(ref).decode("utf-8")
            if revision_for(entry) != entry["revision"]:
                raise KBError("integrity_error", "revision digest mismatch")
            if "audit" in entry:
                from agent_knowledge.records.metadata_audit import validate_audit
                validate_audit(entry["audit"])
            return entry
        return self._cached_value(("entry", stored["revision"], ref["sha256"]), load)

    def _segment(self, ref):
        return self._cached_value(("segment", ref["sha256"]), lambda: json.loads(self.store.get_object(ref)))

    def _state(self, snapshot=None):
        snapshot = snapshot or self.store.snapshot()
        state = {"snapshot": snapshot, "entries": {}, "heads": {}, "requests": {}, "feedback": [],
                 "policy": copy.deepcopy(self.store.initial_policy), "control": {}, "control_checkpoint": ZERO,
                 "content_generation": ZERO, "segments": [], "index_content_generation": None,
                 "index_generation": None, "aliases": {}, "routes": {}}
        for row in snapshot["events"]:
            event = row["event"]
            kind = event["type"]
            if "request_key" in event:
                state["requests"][event["request_key"]] = {"digest": event["request_digest"],
                    "result": dict(event["result"], local_ack={"generation": row["commit"], "sequence": row["sequence"]})}
            if kind == "entries":
                for i, stored in enumerate(event["entries"]):
                    entry = self._entry(stored, event["_objects"][f"body-{i}"])
                    state["entries"][(entry["id"], entry["revision"])] = entry
                    heads = state["heads"].setdefault(entry["id"], set())
                    heads.difference_update(entry["parent_revisions"])
                    heads.add(entry["revision"])
                    for alias in entry["meta"].get("aliases", []):
                        state["aliases"].setdefault(alias, set()).add(entry["id"])
                state["content_generation"] = row["commit"]
            elif kind == "index":
                state["segments"] = copy.deepcopy(event["segments"])
                if event.get("new_level") is not None:
                    state["segments"].append({"level": event["new_level"], "ref": event["_objects"]["segment"]})
                state["index_content_generation"] = event["content_generation"]
                state["index_generation"] = row["commit"]
            elif kind == "feedback":
                state["feedback"].append(event)
            elif kind == "control":
                entry_id = event["entry_id"]
                overlay = state["control"].setdefault(entry_id, {})
                overlay.update(event["changes"])
                state["control_checkpoint"] = row["commit"]
            elif kind == "policy":
                state["policy"] = copy.deepcopy(event["policy"])
                state["policy"]["revision"] = row["commit"]
                state["control_checkpoint"] = row["commit"]
            elif kind == "relation_apply":
                for source in event["sources"]:
                    state["routes"][source["id"]] = {"kind": event["kind"], "targets": copy.deepcopy(event["targets"]),
                        "source_revision": source["revision"], "reason": event["reason"], "proposal_id": event["proposal_id"]}
                    state["control"].setdefault(source["id"], {})["lifecycle"] = "superseded"
                state["control_checkpoint"] = row["commit"]
            elif kind == "publication_activate" and "maintenance" in event:
                from agent_knowledge.structure.projection import maintenance_from_event, project_state
                state = project_state(state, maintenance_from_event(event), row["commit"], event["proposal_id"])
        return state

    def _profile(self, state, permission=None):
        profiles = state["policy"].get("profiles")
        if not isinstance(profiles, dict):
            raise KBError("unavailable")
        profile = profiles.get(self.context.caller)
        try:
            _validate_profile(profile)
        except KBError:
            raise KBError("unavailable") from None
        if (not profile or not profile.get("active") or self.context.model not in profile.get("models", [])
                or (permission and not profile.get(permission))):
            raise KBError("unavailable")
        return profile

    def _visible(self, state, entry):
        profile = self._profile(state)
        scope = entry["scope"]
        return (scope["space"] in profile.get("spaces", []) and
                ((scope["visibility"] == "shared" and profile.get("read_shared"))
                 or (scope["visibility"] == "private" and scope["project"] in profile["projects"])))

    def _overlay(self, state, entry):
        overlay = dict(state["control"].get(entry["id"], {}))
        overlay.setdefault("lifecycle", entry["meta"]["lifecycle"])
        overlay.setdefault("disputes", [])
        if len(state.get("control_heads", state["heads"]).get(entry["id"], [])) > 1:
            overlay["disputes"] = list(overlay["disputes"]) + ["concurrent_revision"]
        overlay["checkpoint"] = state["control_checkpoint"]
        return overlay

    def _public_entry(self, state, entry):
        result = copy.deepcopy(entry)
        for field in ("related_ids", "replacement_ids"):
            result["meta"][field] = [eid for eid in result["meta"].get(field, [])
                if any(self._visible(state, state["entries"][(eid, rev)]) for rev in state["heads"].get(eid, []))]
        result["control"] = self._overlay(state, entry)
        result["control_checkpoint"] = state["control_checkpoint"]
        result["scope_revision"] = state["policy"]["revision"]
        result["generation"] = state["snapshot"]["generation"]
        current = state.get("current_state", state)
        route = current.get("routes", {}).get(entry["id"])
        if route and route["source_revision"] == entry["revision"]:
            result["routing"] = {"kind": route["kind"], "reason": route["reason"], "targets": [dict(ref)
                for ref in route["targets"] if (ref["id"], ref["revision"]) in current["entries"]
                and self._visible(current, current["entries"][(ref["id"], ref["revision"])])]}
        return result

    def _resolve_refs(self, state, entry_id):
        roots = {entry_id} if entry_id in state["heads"] else state["aliases"].get(entry_id, {entry_id})
        leaves, seen, redirected = set(), set(), False
        def walk(eid, revision, path):
            nonlocal redirected
            key = (eid, revision)
            if key in path or len(path) > 64:
                raise KBError("relation_cycle_or_limit")
            entry = state["entries"].get(key)
            if not entry or not self._visible(state, entry):
                raise KBError("unavailable")
            if key in seen:
                return
            if len(seen) >= 256:
                raise KBError("relation_cycle_or_limit")
            seen.add(key)
            route = state.get("routes", {}).get(eid)
            if route and route["source_revision"] == revision:
                redirected = True
                for ref in route["targets"]:
                    walk(ref["id"], ref["revision"], path | {key})
            else:
                leaves.add(key)
        for eid in roots:
            if not state["heads"].get(eid):
                raise KBError("unavailable")
            for revision in state["heads"][eid]:
                walk(eid, revision, set())
        return leaves, redirected

    def _key(self, operation, space, change_id, candidate_revision):
        return digest(canonical([self.context.caller, space, operation,
                                 request_id(change_id), request_id(candidate_revision)]))

    def _replay(self, state, key, request_digest):
        previous = state["requests"].get(key)
        if previous:
            self._check_receipt_scope(state, previous["result"])
            if previous["digest"] != request_digest:
                raise KBError("idempotency_conflict")
            return copy.deepcopy(previous["result"])

    def _check_receipt_scope(self, state, result):
        refs = list(result.get("entries", []))
        if "entry_id" in result:
            refs.append({"id": result["entry_id"], "revision": result["revision"]})
        for ref in refs:
            entry = state["entries"].get((ref["id"], ref["revision"]))
            if not entry or not self._visible(state, entry):
                raise KBError("unavailable")

    def submit(self, request, auto_index=True):
        return self.submit_batch([request], auto_index=auto_index)

    def submit_batch(self, requests, auto_index=True, *, owner_import=False, preview=False,
                     with_budget=False, reviewed=None, body_only=False, owner_edit=False,
                     owner_migration=False):
        if (owner_import or body_only or owner_edit or owner_migration) and self.context.caller != self.store.initial_policy["owner"]:
            raise KBError("unavailable")
        if preview and not (owner_import or body_only or owner_edit or owner_migration):
            raise KBError("invalid_batch")
        if not isinstance(requests, list) or not 1 <= len(requests) <= MAX_BATCH:
            raise KBError("invalid_batch")
        # A batch is one logical operation; per-item identifiers must agree.
        permitted = {"change_id", "candidate_revision", "id", "base_revision", "parent_revisions",
                     "body", "meta", "project", "space", "operation", "requested_share", "actor_claim"}
        if owner_edit:
            permitted.add("edit_generation")
        for request in requests:
            if not isinstance(request, dict) or set(request) - permitted:
                raise KBError("unknown_request_field")
        first = requests[0]
        operation = first.get("operation", "submit")
        if owner_migration and (owner_import or body_only or owner_edit or operation != "migrate"):
            raise KBError("invalid_request")
        if owner_edit:
            required = {"change_id", "candidate_revision", "id", "base_revision", "body", "meta",
                        "space", "project", "edit_generation"}
            if (owner_import or body_only or len(requests) != 1 or operation != "revise"
                    or not required <= set(first) or set(first) - required - {"operation", "actor_claim"}):
                raise KBError("invalid_request")
            if not preview and reviewed is None:
                raise KBError("review_digest_required")
        if body_only and (owner_import or operation != "revise" or len(requests) != 1
                          or set(first) - {"operation", "change_id", "candidate_revision", "id",
                                           "base_revision", "body", "actor_claim"}):
            raise KBError("invalid_request")
        if operation not in {"submit", "revise", "migrate"}:
            raise KBError("unsupported_operation")
        space = logical_name(first.get("space", "personal"))
        key = self._key(operation, space, first.get("change_id"), first.get("candidate_revision"))
        request_digest = digest(canonical(requests))
        if reviewed is not None and (not (owner_import or owner_edit or owner_migration) or preview or reviewed != request_digest):
            raise KBError("review_digest_mismatch")
        with self.store.locked():
            state = self._state()
            profile = self._profile(state, "write")
            if (owner_edit or owner_migration) and state["policy"].get("owner") != self.context.caller:
                raise KBError("unavailable")
            if space not in profile["spaces"]:
                raise KBError("unavailable")
            for req in requests:
                if (req.get("change_id") != first["change_id"] or req.get("candidate_revision") != first["candidate_revision"]
                        or req.get("space", "personal") != space or req.get("operation", "submit") != operation):
                    raise KBError("inconsistent_batch")
                if req.get("project", profile["projects"][0]) not in profile["projects"]:
                    raise KBError("unavailable")
            replay = self._replay(state, key, request_digest)
            if replay:
                return self._enrich_ack(state, replay)
            if owner_edit:
                from agent_knowledge.records.edit import editable
                if first["edit_generation"] is None:
                    raise KBError("invalid_generation")
                parent = editable(self, state, first["id"], first["base_revision"], first["edit_generation"])
                if parent["scope"] != {"space": space, "visibility": "private", "project": first["project"]}:
                    raise KBError("scope_change_requires_maintenance")
            if body_only:
                eid = valid_id(first.get("id"))
                base = first.get("base_revision")
                if not isinstance(base, str) or state["heads"].get(eid) != {base}:
                    raise KBError("stale_base_revision")
                parent = state["entries"][(eid, base)]
                if not self._visible(state, parent) or state["policy"].get("owner") != self.context.caller:
                    raise KBError("unavailable")
                overlay = self._overlay(state, parent)
                from agent_knowledge.structure.projection import routed_revision
                if (state["snapshot"]["incomplete"] or routed_revision(state, eid, base)
                        or overlay["lifecycle"] != "active" or overlay["disputes"]
                        or parent["meta"].get("dispute_refs")):
                    raise KBError("review_required")
                # Keep the submitted digest stable across retries. Expand only after replay.
                requests = [dict(first, meta=parent["meta"], project=parent["scope"]["project"])]
            if owner_import:
                from agent_knowledge.records.batch import validate_rows
                validate_rows(self, state, requests)
            entries, objects, outcomes = [], {}, []
            reading = []
            batch_ids = {valid_id(req["id"]) for req in requests if "id" in req}
            seen_ids, batch_aliases = set(), set()
            for i, req in enumerate(requests):
                project = logical_name(req.get("project", profile["projects"][0]))
                meta = normalize_meta(req.get("meta"), req.get("body"), extension_registry=self.extension_registry)
                if not meta["project_ids"]:
                    meta["project_ids"] = [project]
                if body_only and canonical(meta) != canonical(req["meta"]):
                    raise KBError("review_required")
                entry_id = valid_id(req["id"]) if "id" in req else str(uuid.uuid4())
                if entry_id in seen_ids or entry_id in state["aliases"] or entry_id in batch_aliases:
                    raise KBError("duplicate_batch_id")
                seen_ids.add(entry_id)
                heads = state["heads"].get(entry_id, set())
                parents = req.get("parent_revisions", [req["base_revision"]] if req.get("base_revision") else [])
                if not isinstance(parents, list) or any(not isinstance(x, str) for x in parents):
                    raise KBError("invalid_parents")
                if heads:
                    if not all(self._visible(state, state["entries"][(entry_id, rev)]) for rev in heads):
                        raise KBError("unavailable")
                    route = state["routes"].get(entry_id)
                    if route and route["kind"] not in {"leaf_split", "leaf_merge", "deduplicate", "generalize"}:
                        raise KBError("superseded_entry", "revise a current replacement")
                    if operation != "revise" or not parents:
                        raise KBError("base_revision_required")
                    if any((entry_id, rev) not in state["entries"] or not self._visible(state, state["entries"][(entry_id, rev)]) for rev in parents):
                        raise KBError("unavailable")
                    old_scope = state["entries"][(entry_id, parents[0])]["scope"]
                    if old_scope != {"space": space, "visibility": "private", "project": project}:
                        raise KBError("scope_change_requires_maintenance")
                elif parents or operation == "revise":
                    raise KBError("base_revision_unavailable")
                for related in meta["related_ids"] + meta["replacement_ids"]:
                    if related == entry_id:
                        raise KBError("invalid_relation")
                    if related not in state["heads"]:
                        if operation == "migrate" and related in batch_ids:
                            continue
                        raise KBError("invalid_relation")
                    if not all(self._visible(state, state["entries"][(related, r)]) for r in state["heads"][related]):
                        raise KBError("unavailable")
                for alias in meta["aliases"]:
                    if alias in state["heads"] or alias in batch_ids or alias in batch_aliases or alias == entry_id:
                        raise KBError("alias_conflict")
                    if alias in state["aliases"] and state["aliases"][alias] != {entry_id}:
                        raise KBError("alias_conflict")
                    batch_aliases.add(alias)
                from agent_knowledge.records.metadata_audit import actor_for, create_audit
                actor = actor_for(self.context.caller, operation, req.get("actor_claim"), self.actor_identity)
                parent_entries = [state["entries"][(entry_id, rev)] for rev in sorted(set(parents))]
                if (len(parent_entries) == 1 and parent_entries[0]["body"] == req["body"]
                        and canonical(parent_entries[0]["meta"]) == canonical(meta)):
                    if heads != set(parents):
                        raise KBError("stale_base_revision")
                    # Receipt is durable, but no revision or update time is invented.
                    outcomes.append({"id": entry_id, "revision": parent_entries[0]["revision"], "state": "unchanged"})
                    if with_budget:
                        from agent_knowledge.search.pages import entry_budget
                        reading.append(dict(line=i + 1, **entry_budget(parent_entries[0], req["body"])))
                    continue
                entry = {"id": entry_id, "body": req["body"], "meta": meta,
                         "scope": {"space": space, "visibility": "private", "project": project},
                         "parent_revisions": sorted(set(parents)), "author": self.context.caller,
                         "schema_version": SCHEMA_VERSION,
                         "audit": create_audit(req["body"], meta, parent_entries, actor, self.clock(), imported=operation == "migrate")}
                entry["revision"] = revision_for(entry)
                if with_budget:
                    from agent_knowledge.search.pages import entry_budget
                    reading.append(dict(line=i + 1, **entry_budget(entry, req["body"], owner_details=owner_import or owner_edit)))
                objects[f"body-{len(entries)}"] = entry.pop("body").encode("utf-8")
                entries.append(entry)
                outcomes.append({"id": entry_id, "revision": entry["revision"],
                                 "state": "disputed" if heads - set(parents) else "saved"})
            if entries and len(state["entries"]) + len(entries) > state["policy"]["entry_limit"]:
                raise KBError("capacity_blocked")
            result = {"contract_version": CONTRACT_VERSION, "change_id": first["change_id"],
                      "candidate_revision": first["candidate_revision"], "entries": outcomes,
                      "shared_receipt": None, "backup_ack": None,
                      "sharing": "local_only", "requested_share": bool(first.get("requested_share", False))}
            if with_budget:
                result["reading"] = reading
            if owner_import:
                from agent_knowledge.search.pages import evidence_rows
                sources = {ref["source_id"] for entry in entries for ref in evidence_rows(entry["meta"])}
                result.update(request_digest=request_digest, digest_version="canonical-json-sha256-v1",
                              duplicate_check="exact_title_and_body", near_duplicate_check="not_performed",
                              distinct_pageable_sources_in_batch=len(sources))
            if body_only:
                result.update(base_revision=first["base_revision"], metadata_preserved=True,
                              body_changed=bool(entries))
            if owner_migration:
                result.update(request_digest=request_digest, digest_version="canonical-json-sha256-v1",
                              max_batch=MAX_BATCH, validation="metadata_scope_and_relations",
                              capacity="checked_on_commit")
            if owner_edit:
                changed = sorted(k for k in set(parent["meta"]) | set(meta)
                                 if (k in parent["meta"]) != (k in meta) or parent["meta"].get(k) != meta.get(k))
                result.update(request_digest=request_digest, digest_version="canonical-json-sha256-v1",
                              base_revision=first["base_revision"], edit_generation=first["edit_generation"],
                              body_changed=parent["body"] != first["body"], changed_metadata_fields=changed,
                              scope_preserved=True)
            if preview:
                return {k: v for k, v in dict(result, state="preview", count=len(requests)).items()
                        if k not in ("entries", "shared_receipt", "backup_ack", "sharing", "requested_share")}
            if first.get("requested_share"):
                result["publication_lint"] = sorted(set(public_scan(requests)))
                result["sharing"] = "quarantined" if result["publication_lint"] else "requires_registered_publication_adapter"
            appended = self.store.append({"type": "entries" if entries else "entry_receipt", "entries": entries, "request_key": key,
                "request_digest": request_digest, "result": result}, objects)
            result["local_ack"] = appended
        if auto_index and entries:
            try:
                self.reindex()
            except (KBError, OSError) as error:
                result["index_error"] = getattr(error, "code", "io_error")
        return self._enrich_ack(self._state(), result)

    def _enrich_ack(self, state, result):
        self._check_receipt_scope(state, result)
        result = copy.deepcopy(result)
        result["searchable_generation"] = state["index_generation"] if state["index_content_generation"] == state["content_generation"] else None
        result["control_checkpoint"] = state["control_checkpoint"]
        result["backup_ack"] = self._backup_summary(state)
        return result

    def _backup_summary(self, state):
        if not any(row["event"]["type"] == "backup_receipt" for row in state["snapshot"]["events"]):
            return None
        from agent_knowledge.storage.recovery_receipts import RecoveryReceipts
        return RecoveryReceipts(self).summary(state)

    def reindex(self):
        from agent_knowledge.search.index import build_segment, merge_segments
        with self.store.locked():
            state = self._state()
            self._profile(state, "write")
            if state["index_content_generation"] == state["content_generation"]:
                return {"searchable_generation": state["index_generation"]}
            # Include each new immutable revision once. Segment-level doubling
            # bounds live segments; historical physical segments are retained.
            indexed = set()
            segments = []
            for seg in state["segments"]:
                data = self._segment(seg["ref"])
                segments.append((seg, data))
                indexed.update(tuple(x) for x in data.get("revision_keys", []))
            new_entries = [entry for key, entry in state["entries"].items() if key not in indexed]
            segment = build_segment(new_entries)
            level = 0
            while segments and segments[-1][0]["level"] == level:
                segment = merge_segments([segments.pop()[1], segment]); level += 1
            ack = self.store.append({"type": "index", "content_generation": state["content_generation"],
                                    "segments": [x[0] for x in segments], "new_level": level},
                                   {"segment": canonical(segment)})
            return {"searchable_generation": ack["generation"]}

    def read(self, entry_id, revision=None, generation=None):
        current = self._state()
        self._profile(current)
        state = current
        if generation and generation != current["snapshot"]["generation"]:
            events = current["snapshot"]["events"]
            match = next((i for i, row in enumerate(events) if row["commit"] == generation), None)
            if match is None:
                raise KBError("unavailable")
            state = self._state({"events": events[:match + 1], "generation": generation, "sequence": match + 1, "incomplete": []})
            state["policy"] = current["policy"]
            state["control"] = current["control"]
            state["control_checkpoint"] = current["control_checkpoint"]
            state["control_heads"] = current["heads"]
            state["current_state"] = current
        if revision:
            ids = {entry_id} if entry_id in state["heads"] else state["aliases"].get(entry_id, {entry_id})
            refs = {(eid, revision) for eid in ids}
            redirected = False
        else:
            refs, redirected = self._resolve_refs(state, entry_id)
        entries = []
        for key in sorted(refs):
            entry = state["entries"].get(key)
            if entry and self._visible(state, entry):
                entries.append(self._public_entry(state, entry))
        if not entries:
            raise KBError("unavailable")
        return {"entries": entries, "generation": state["snapshot"]["generation"], "redirected": redirected,
                "control_checkpoint": current["control_checkpoint"]}

    def search(self, query, limit=5, project=None, only_project=False, *, required=()):
        from agent_knowledge.search.index import query_segments, INDEX_VERSION, required_keys
        from agent_knowledge.structure.projection import routed_revision
        state = self._state(); self._profile(state)
        if not isinstance(query, str) or not query.strip() or len(query) > 2000 or not 1 <= limit <= 50:
            raise KBError("invalid_query")
        allowed = {(eid, rev) for eid, heads in state["heads"].items() for rev in heads
                   if not routed_revision(state, eid, rev) and self._visible(state, state["entries"][(eid, rev)])}
        segments = [self._segment(seg["ref"]) for seg in state["segments"]]
        if required != ():
            allowed = required_keys(segments, allowed, required)
        matches = query_segments(segments, query, allowed, limit=limit, project=project, only_project=only_project)
        if query in state["heads"] or query in state["aliases"]:
            try:
                exact_refs, _ = self._resolve_refs(state, query)
            except KBError as error:
                if error.code != "unavailable":
                    raise
                exact_refs = set()
            exact = [{"id": eid, "revision": rev, "score": 1000.0, "match_status": "found",
                      "snippet": state["entries"][(eid, rev)]["meta"]["summary"], "section": "identity"}
                     for eid, rev in sorted(exact_refs)
                       if not required or (eid, rev) in allowed
                     if not only_project or project in state["entries"][(eid, rev)]["meta"]["project_ids"]]
            exact_keys = {(h["id"], h["revision"]) for h in exact}
            matches = (exact + [h for h in matches if (h["id"], h["revision"]) not in exact_keys])[:limit]
        for hit in matches:
            entry = state["entries"][(hit["id"], hit["revision"])]
            hit["title"] = entry["meta"]["title"]
            hit["preconditions"] = copy.deepcopy(entry["meta"]["preconditions"])
            hit["control"] = self._overlay(state, entry)
            hit["generation"] = state["snapshot"]["generation"]
            hit["control_checkpoint"] = state["control_checkpoint"]
        status = "found" if any(x.get("match_status") == "found" for x in matches) else "weak_match" if matches else "no_match"
        return {"contract_version": CONTRACT_VERSION, "matches": matches, "match_status": status,
                "coverage_status": "complete" if state["index_content_generation"] == state["content_generation"] else "incomplete",
                "effective_scope": {"projects": self._profile(state)["projects"], "project_filter": project if only_project else None},
                "sync_state": {"mode": "local", "remote_configured": False, "shared_commit": None},
                "generation": state["snapshot"]["generation"], "index_generation": state["index_generation"],
                "control_checkpoint": state["control_checkpoint"], "scope_revision": state["policy"]["revision"],
                "search_policy_version": INDEX_VERSION}

    def assess(self, entry_id, revision, environment, purpose="reference"):
        from agent_knowledge.search.assess import assess, validate_response
        entry = self.read(entry_id, revision)["entries"][0]
        self.extension_registry.validate(entry["meta"].get("extensions", {}),
                                         required=entry["meta"].get("required_extensions", []))
        # A schema registry understands shapes, not custom applicability semantics.
        if entry["meta"].get("required_extensions"):
            raise KBError("unsupported_extension_use", "required extension semantics need a reviewed interpreter")
        result = assess(entry, environment, purpose, entry["control"])
        validate_response(result)
        result.update({"id": entry_id, "revision": revision, "generation": entry["generation"],
                       "control_checkpoint": entry["control_checkpoint"], "scope_revision": entry["scope_revision"]})
        return result

    def describe(self, entry_id, revision=None, generation=None):
        from agent_knowledge.records.metadata_audit import describe_entry
        result = self.read(entry_id, revision, generation)
        return {"schema": "knowledge-descriptions/1", "entries": [describe_entry(e) for e in result["entries"]],
                "generation": result["generation"], "control_checkpoint": result["control_checkpoint"],
                "redirected": result["redirected"]}

    def feedback(self, change_id, candidate_revision, entry_id, revision, outcome, evidence=None):
        if outcome not in {"succeeded", "partially_succeeded", "failed", "aborted", "not_executed"}:
            raise KBError("invalid_outcome")
        evidence = evidence or []
        if not isinstance(evidence, list) or len(canonical(evidence)) > 20000:
            raise KBError("invalid_evidence")
        with self.store.locked():
            state = self._state(); self._profile(state, "feedback")
            entry = state["entries"].get((entry_id, revision))
            if not entry or not self._visible(state, entry):
                raise KBError("unavailable")
            key = self._key("feedback", entry["scope"]["space"], change_id, candidate_revision)
            payload = {"entry_id": entry_id, "revision": revision, "outcome": outcome, "evidence": evidence}
            sha = digest(canonical(payload))
            replay = self._replay(state, key, sha)
            if replay:
                return replay
            result = {"state": "saved", "entry_id": entry_id, "revision": revision, "verification_changed": False}
            ack = self.store.append({"type": "feedback", "request_key": key, "request_digest": sha,
                "result": result, "author": self.context.caller, **payload})
            return dict(result, local_ack=ack)

    def status(self, change_id=None, candidate_revision="1", operation="submit", space="personal"):
        from agent_knowledge.structure.projection import routed_revision
        state = self._state(); self._profile(state)
        if change_id:
            previous = state["requests"].get(self._key(operation, space, change_id, candidate_revision))
            return self._enrich_ack(state, previous["result"]) if previous else {"state": "not_acknowledged"}
        return {"contract_version": CONTRACT_VERSION, "mode": "local", "network_enabled": False,
                "entries_visible": sum(1 for eid, heads in state["heads"].items() for rev in heads if self._visible(state, state["entries"][(eid, rev)])),
                "entries_current": sum(1 for eid, heads in state["heads"].items() for rev in heads
                                       if not routed_revision(state, eid, rev) and self._visible(state, state["entries"][(eid, rev)])),
                "generation": state["snapshot"]["generation"], "control_checkpoint": state["control_checkpoint"],
                "searchable_generation": state["index_generation"] if state["index_content_generation"] == state["content_generation"] else None,
                "shared_receipt": None, "backup_ack": self._backup_summary(state), "storage": self.store.stats(),
                "incomplete_artifacts": len(state["snapshot"]["incomplete"])}

    def authorized_entries(self):
        from agent_knowledge.structure.projection import routed_revision
        state = self._state(); self._profile(state, "export")
        return [self._public_entry(state, state["entries"][(eid, rev)]) for eid, heads in state["heads"].items()
                for rev in heads if not routed_revision(state, eid, rev) and self._visible(state, state["entries"][(eid, rev)])]

    def _authorize_full_export(self, state):
        """Whole-store backup includes opaque interrupted writes and policy history.

        Require coverage of every historically registered scope, not merely
        committed entries. Local Store writers are trusted; this is not a
        classification mechanism for files placed by a malicious OS process.
        """
        owner = self.store.initial_policy["owner"]
        if self.context.caller != owner or state["policy"].get("owner") != owner:
            raise KBError("unavailable")
        policies = [self.store.initial_policy] + [row["event"]["policy"]
            for row in state["snapshot"]["events"] if row["event"]["type"] == "policy"]
        # Validate exact types before interpreting ANY historical permission.
        for policy in policies:
            if (not isinstance(policy, dict) or policy.get("owner") != owner
                    or not isinstance(policy.get("profiles"), dict)):
                raise KBError("unavailable")
            for caller, historical in policy["profiles"].items():
                try:
                    logical_name(caller); _validate_profile(historical)
                except KBError:
                    raise KBError("unavailable") from None
        profile = self._profile(state, "export")
        if any(not self._visible(state, entry) for entry in state["entries"].values()):
            raise KBError("unavailable")
        for policy in policies:
            profiles = policy.get("profiles")
            if policy.get("owner") != owner or not isinstance(profiles, dict):
                raise KBError("unavailable")
            for historical in profiles.values():
                if not isinstance(historical, dict):
                    raise KBError("unavailable")
                for field in ("projects", "spaces"):
                    values = historical.get(field)
                    if (not isinstance(values, list) or any(not isinstance(v, str) for v in values)
                            or not set(values).issubset(profile.get(field, []))):
                        raise KBError("unavailable")
                if historical.get("read_shared") and not profile.get("read_shared"):
                    raise KBError("unavailable")
        return profile

    def maintenance_policy(self, profiles):
        """Trusted in-process maintenance/test API; deliberately absent from CLI."""
        if self.context.caller != self.store.initial_policy["owner"]:
            raise KBError("unavailable")
        with self.store.locked():
            state = self._state(); self._profile(state, "write")
            if not isinstance(profiles, dict) or self.context.caller not in profiles:
                raise KBError("invalid_policy")
            for caller, profile in profiles.items():
                logical_name(caller)
                _validate_profile(profile)
            policy = copy.deepcopy(state["policy"]); policy["profiles"] = copy.deepcopy(profiles)
            return self.store.append({"type": "policy", "policy": policy})

    def maintenance_control(self, entry_id, changes):
        """Append a local trusted lifecycle decision, not text-provided authority."""
        if self.context.caller != self.store.initial_policy["owner"]:
            raise KBError("unavailable")
        if set(changes) - {"lifecycle", "disputes"} or changes.get("lifecycle", "active") not in {"active", "deprecated", "superseded"}:
            raise KBError("invalid_control")
        with self.store.locked():
            state = self._state(); self._profile(state, "write")
            if entry_id not in state["heads"]:
                raise KBError("unavailable")
            return self.store.append({"type": "control", "entry_id": entry_id, "changes": changes})
