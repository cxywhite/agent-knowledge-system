"""Reviewed, atomic structural maintenance with append-only compensation.

Only trusted local installation code supplies review/publish authority. Plans,
knowledge bodies and reviewer output never grant it. No filesystem/network API.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone

from agent_knowledge.catalog.service import Catalog
from agent_knowledge.catalog.review_contract import SCHEMA, ReviewDecision, checked_decision, policy_digest
from agent_knowledge.catalog.snapshot import baseline, build_packet, _bounded, _catalog_at, _project
from agent_knowledge.catalog.controller import Publications
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.records.service import Context, Service
from agent_knowledge.structure.contract import SCHEMA as STRUCTURE_SCHEMA, clean_change
from agent_knowledge.structure.plans import prepare_records, compensation_change
from agent_knowledge.structure.projection import project_catalog, project_state, validate_maintenance
from agent_knowledge.structure.validation import validate_change, duplicate_candidates, _Boundary
from agent_knowledge.usage.contract import identifier, require, sha


STRUCTURE_CRITERIA = {
    "version": "local-structure-review/1",
    "checks": ["complete_before_and_after", "each_declared_target_and_historical_ancestor",
               "stable_ids_aliases_and_exact_revisions", "all_fixed_query_targets",
               "per_target_conditions_evidence_and_dependencies", "source_independence",
               "counterexamples_and_no_verification_inflation", "current_scope_and_controls",
               "compensation_preserves_new_work", "inherited_structure_and_prior_conflicts"],
}


class StructurePublications(Publications):
    def _fresh(self, proposal, state, cat, policy, log):
        conflicts = sorted({item["publication_revision"] for item in log["published"].values()
            if item["review_id"] in log["conflicts"] and set(item["scope_projects"]) & set(policy.projects)})
        return (super()._fresh(proposal, state, cat, policy, log) and
                proposal["packet"].get("prior_conflicts") == conflicts)

    def _historical(self, revision, state, log):
        publication = next((p for p in log["published"].values()
                            if p["publication_revision"] == revision), None)
        require(publication is not None, "unavailable")
        require(publication["review_id"] not in log["conflicts"], "review_conflict")
        events = state["snapshot"]["events"]
        generation = publication["source_generation"]
        if "maintenance" in publication:
            generation = next(row["commit"] for row in events
                if row["event"].get("publication_revision") == revision)
        position = next(i for i, row in enumerate(events) if row["commit"] == generation)
        historical = self.service._state({"events": events[:position + 1], "generation": generation,
                                          "sequence": events[position]["sequence"], "incomplete": []})
        historical["policy"] = state["policy"]
        historical["historical_publication_projects"] = tuple(publication["scope_projects"])
        return historical, _catalog_at(self.service, historical)

    def _restore_scope(self, historical, policy):
        projects = tuple(p for p in policy.projects if p in historical["historical_publication_projects"])
        require(bool(projects), "unavailable")
        return projects

    def _restore_authorized(self, state, cat, objects, entries, projects, reviewer=None):
        for reader in (self.catalog, reviewer) if reviewer else (self.catalog,):
            boundary = _Boundary(reader.service, state, cat, projects)
            for row in objects:
                require(row["scope"]["project"] in projects, "unavailable")
                reader._lookup(state, cat, row["kind"], row["id"], row["revision"])
                boundary.object((row["kind"], row["id"]))
                if row["kind"] == "binding":
                    for ref in [row["definition"]["ref"], *row["definition"]["required_refs"]]:
                        boundary.dependencies(ref)
            for entry in entries:
                ref = {"knowledge_space": cat["space"], "id": entry["id"], "revision": entry["revision"]}
                boundary.entry(ref)
                boundary.dependencies(ref)

    def _proposal(self, proposal_id, state, cat, policy, log):
        """Authorize saved previews even when their new objects are not live yet."""
        identifier(proposal_id)
        proposal = log["proposals"].get(proposal_id)
        require(proposal is not None and "maintenance" in proposal["packet"], "unavailable")
        packet = proposal["packet"]
        require(set(packet["scope_projects"]) <= set(policy.projects), "unavailable")
        validate_maintenance(packet["maintenance"])
        preview = dict(cat, objects={(r["kind"], r["id"]): r for r in packet["objects"]})
        for obj in packet["objects"] + packet["before"]["objects"]:
            require(self.service._visible(state, obj), "unavailable")
            current = cat["objects"].get((obj["kind"], obj["id"]))
            if current is not None:
                require(self.catalog._visible(state, cat, current), "unavailable")
        for obj in packet["objects"]:
            require(self.catalog._visible(state, preview, obj), "unavailable")
        for entry in packet["knowledge"] + packet["before"]["knowledge"]:
            ref = {"knowledge_space": packet["knowledge_space"], "id": entry["id"],
                   "revision": entry["revision"]}
            self.catalog._entry(state, cat, ref)
            require(entry["scope"]["project"] in policy.projects and
                    all(state["entries"][(entry["id"], rev)]["scope"]["project"] in policy.projects
                        for rev in state["heads"].get(entry["id"], [])), "unavailable")
        historical = packet.get("restore_source")
        if historical:
            require(set(historical["scope_projects"]) <= set(policy.projects), "unavailable")
            self._restore_authorized(state, cat, historical["objects"], historical["knowledge"],
                                     historical["scope_projects"])
        return proposal

    def _build(self, proposal_id, state, cat, policy, log, change, recorded_at, reason, questions,
               compensation_request=None):
        change = clean_change(change)
        if compensation_request is not None:
            historical, history_cat = self._historical(compensation_request["restore_from"], state, log)
            restore_projects = self._restore_scope(historical, policy)
            planned = compensation_change(state, cat, historical, history_cat, restore_projects,
                compensation_request["fallback_category_id"], max_pending=compensation_request["max_pending"],
                restore_from=compensation_request["restore_from"])
            require(planned == change, "stale_compensation")
        records = prepare_records(self.service, state, cat, policy, change, recorded_at)
        bundle = validate_maintenance({"schema": STRUCTURE_SCHEMA, "change": change,
            "records": records, "recorded_at": recorded_at, "reason": reason})
        # A deterministic preview checkpoint, never a Store commit or authority.
        checkpoint = digest(canonical(bundle))
        after_cat = project_catalog(cat, bundle, checkpoint, proposal_id)
        impact = validate_change(self.service, state, cat, after_cat, policy, change)
        after_state = project_state(state, bundle, checkpoint, proposal_id)
        extra_refs = change["evidence"]["source_refs"] + change["evidence"]["counterexamples"]
        packet = build_packet(self.catalog, after_state, after_cat, policy, self._active(log),
                              reason, questions, include_routes=True, extra_refs=extra_refs)
        before_cat, before_entries = _project(state, cat, policy.projects, policy.max_objects,
                                             policy.max_entries, include_routes=True, extra_refs=extra_refs)
        reviewer = Catalog(Service(self.store, Context(policy.reviewer, self.service.context.model),
                                    clock=self.service.clock,
                                    extension_registry=self.service.extension_registry))
        for row in before_cat["objects"].values():
            for reader in (self.catalog, reviewer):
                require(reader._visible(state, before_cat, row), "unavailable")
        for key in before_entries:
            ref = {"knowledge_space": cat["space"], "id": key[0], "revision": key[1]}
            for reader in (self.catalog, reviewer):
                reader._entry(state, before_cat, ref)
        packet["baseline"] = baseline(state, cat, self._active(log))
        packet["maintenance"] = bundle
        packet["structure_criteria"] = STRUCTURE_CRITERIA
        packet["impact"] = impact
        packet["before"] = {
            "objects": [before_cat["objects"][key] for key in sorted(before_cat["objects"])],
            "knowledge": [before_entries[key] for key in sorted(before_entries)],
            "routes": {eid: copy.deepcopy(route) for eid, route in state["routes"].items()
                       if (eid, route["source_revision"]) in before_entries},
            "category_routes": before_cat.get("category_routes", {}),
            "controls": [{"id": key[0], "revision": key[1],
                          "control": self.service._overlay(state, before_entries[key])}
                         for key in sorted(before_entries)],
        }
        # A new review must explicitly review inherited changes even when an
        # older publication's receipt has since become contradictory.
        packet["prior_conflicts"] = sorted({item["publication_revision"]
            for item in log["published"].values() if item["review_id"] in log["conflicts"]
            and set(item["scope_projects"]) & set(policy.projects)})
        if compensation_request is not None:
            packet["compensation_request"] = copy.deepcopy(compensation_request)
        if change["restore_from"] is not None:
            historical, history_cat = self._historical(change["restore_from"], state, log)
            restore_projects = self._restore_scope(historical, policy)
            selected_cat, selected_entries = _project(historical, history_cat, restore_projects,
                policy.max_objects, policy.max_entries, include_routes=True)
            self._restore_authorized(state, cat, selected_cat["objects"].values(),
                                     selected_entries.values(), restore_projects, reviewer)
            # Manually authored restore proposals have the same historical
            # scope boundary as generated compensation plans.
            require(all(row["scope"]["project"] in restore_projects for row in records), "unavailable")
            packet["restore_source"] = {"publication_revision": change["restore_from"],
                "scope_projects": list(restore_projects),
                "objects": [selected_cat["objects"][key] for key in sorted(selected_cat["objects"])],
                "knowledge": [selected_entries[key] for key in sorted(selected_entries)]}
        _bounded(packet, policy.max_packet_bytes)
        return packet

    def _propose_locked(self, proposal_id, change, reason, questions, state, cat, policy, log,
                        compensation_request=None):
        change = clean_change(change)
        fingerprint = digest(canonical({"action": "structure-propose", "change": change,
                                         "reason": reason, "questions": questions,
                                         "compensation_request": compensation_request}))
        old = log["operations"].get(proposal_id)
        if old:
            require(old["type"] == "publication_proposal" and old["fingerprint"] == fingerprint, "id_conflict")
            return self._status(self._proposal(proposal_id, state, cat, policy, log), state, cat, policy, log)
        now = self.service.clock()
        require(isinstance(now, datetime) and now.utcoffset() is not None, "invalid_service_clock")
        recorded_at = now.astimezone(timezone.utc).isoformat()
        packet = self._build(proposal_id, state, cat, policy, log, change, recorded_at, reason, questions,
                             compensation_request)
        value = {"type": "publication_proposal", "operation_id": proposal_id,
                 "fingerprint": fingerprint, "packet": packet, "packet_digest": digest(canonical(packet))}
        self._append(value, log)
        return {"state": "proposed", "proposal_id": proposal_id, "packet_digest": value["packet_digest"]}

    def propose(self, proposal_id, *, change, reason, questions):
        identifier(proposal_id)
        with self.store.locked():
            state, cat, policy, log = self._load()
            return self._propose_locked(proposal_id, change, reason, questions, state, cat, policy, log)

    def publish(self, operation_id, proposal_id, review_id):
        for value in (operation_id, proposal_id, review_id):
            identifier(value)
        fingerprint = digest(canonical({"action": "structure-publish", "proposal_id": proposal_id,
                                         "review_id": review_id}))
        with self.store.locked():
            state, cat, policy, log = self._load()
            proposal = self._proposal(proposal_id, state, cat, policy, log)
            old = log["operations"].get(operation_id)
            if old:
                require(old["type"] == "publication_activate" and old["fingerprint"] == fingerprint, "id_conflict")
                return self._status(proposal, state, cat, policy, log)
            require(proposal_id not in log["published"], "already_published")
            require(self._fresh(proposal, state, cat, policy, log), "stale_proposal")
            require(log["head"].get(proposal_id) == review_id, "stale_review")
            require(review_id not in log["conflicts"], "review_conflict")
            receipt = log["decisions"].get(review_id)
            require(receipt is not None and receipt["decision"] == "approved", "review_not_approved")
            require(policy.publisher == self.service.context.caller and policy.publish_grant_revision is not None,
                    "publication_grant_required")
            checked_decision(ReviewDecision(**receipt), review_id, proposal["packet_digest"], policy)
            require(log["claims"][review_id]["policy_digest"] == policy_digest(policy), "stale_review_authority")
            saved = proposal["packet"]
            bundle = saved["maintenance"]
            verified = self._build(proposal_id, state, cat, policy, log, bundle["change"],
                                   bundle["recorded_at"], saved["reason"], saved["questions"],
                                   saved.get("compensation_request"))
            verified["baseline"]["source_generation"] = saved["baseline"]["source_generation"]
            require(digest(canonical(verified)) == proposal["packet_digest"], "stale_proposal")
            event = {"schema": SCHEMA, "type": "publication_activate", "operation_id": operation_id,
                     "fingerprint": fingerprint, "proposal_id": proposal_id, "review_id": review_id,
                     "packet_digest": proposal["packet_digest"], "source_generation": saved["baseline"]["source_generation"],
                     "scope_projects": saved["scope_projects"], "maintenance": bundle}
            event["publication_revision"] = digest(canonical(event))
            self._append({k: v for k, v in event.items() if k != "schema"}, log)
            return {"state": "published", "proposal_id": proposal_id,
                    "publication_revision": event["publication_revision"], "publication_operation_id": operation_id}

    def compensate(self, proposal_id, *, restore_from, fallback_category_id, max_pending=64, reason, questions):
        identifier(proposal_id)
        sha(restore_from)
        identifier(fallback_category_id)
        with self.store.locked():
            state, cat, policy, log = self._load()
            # Retry resolves the recorded plan, never replans against newer work.
            old = log["proposals"].get(proposal_id)
            if old:
                saved = self._proposal(proposal_id, state, cat, policy, log)
                request = saved["packet"].get("compensation_request")
                require(request == {"restore_from": restore_from, "fallback_category_id": fallback_category_id,
                                     "max_pending": max_pending, "reason": reason, "questions": questions}, "id_conflict")
                return self._status(saved, state, cat, policy, log)
            historical, historical_cat = self._historical(restore_from, state, log)
            restore_projects = self._restore_scope(historical, policy)
            selected, entries = _project(historical, historical_cat, restore_projects,
                policy.max_objects, policy.max_entries, include_routes=True)
            self._restore_authorized(state, cat, selected["objects"].values(), entries.values(), restore_projects)
            change = compensation_change(state, cat, historical, historical_cat, restore_projects,
                                         fallback_category_id, max_pending=max_pending, restore_from=restore_from)
            # Use the same deterministic proposal path; compensation metadata
            # belongs to the reviewed change, not a second mutation.
            request = {"restore_from": restore_from, "fallback_category_id": fallback_category_id,
                       "max_pending": max_pending, "reason": reason, "questions": questions}
            return self._propose_locked(proposal_id, change, reason, questions, state, cat, policy, log, request)

    def duplicates(self, limit=20):
        with self.store.locked():
            state, cat, policy, _ = self._load()
            return duplicate_candidates(self.service, state, cat, policy.projects, limit=limit)
