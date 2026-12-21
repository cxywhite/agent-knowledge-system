"""Reviewed split/merge routing with immutable proposals and preserved originals.

Targets are ordinary saved entries. Proposals never activate routes. Review is a
trusted in-process adapter operation requiring an explicitly registered reviewer
different from the proposer; neither CLI nor stdio accepts reviewer impersonation.
The reviewer judges semantic coverage; deterministic checks preserve exact source
evidence and evaluate declared regression questions against the target bodies.
"""
from __future__ import annotations

import copy
import re

from agent_knowledge.records.model import request_id, valid_id, text
from agent_knowledge.storage.safeio import KBError, canonical, digest


def _references(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 32:
        raise KBError("invalid_relation_references")
    refs = []
    for ref in values:
        if not isinstance(ref, dict) or set(ref) != {"id", "revision"}:
            raise KBError("invalid_relation_reference")
        valid_id(ref["id"])
        if not isinstance(ref["revision"], str) or not re.fullmatch(r"[0-9a-f]{64}", ref["revision"]):
            raise KBError("invalid_revision")
        refs.append(dict(ref))
    if len({r["id"] for r in refs}) != len(refs):
        raise KBError("duplicate_relation_reference")
    return sorted(refs, key=lambda r: r["id"])


class Relations:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    def _journal(self, state):
        proposals, reviews, applied = {}, {}, {}
        for row in state["snapshot"]["events"]:
            event = row["event"]
            if event["type"] == "relation_proposal":
                proposals[event["proposal_id"]] = event
            elif event["type"] == "relation_review":
                reviews[event["review_id"]] = event
            elif event["type"] == "relation_apply":
                applied[event["proposal_id"]] = {"state": "applied", "proposal_id": event["proposal_id"],
                    "review_id": event["review_id"], "local_ack": {"generation": row["commit"], "sequence": row["sequence"]}}
        return proposals, reviews, applied

    def _visible_refs(self, state, refs, current=False):
        entries = []
        for ref in refs:
            entry = state["entries"].get((ref["id"], ref["revision"]))
            if not entry or not self.service._visible(state, entry):
                raise KBError("unavailable")
            if current:
                overlay = self.service._overlay(state, entry)
                if (state["heads"].get(ref["id"]) != {ref["revision"]}
                        or ref["id"] in state.get("routes", {}) or overlay["lifecycle"] != "active"
                        or overlay.get("disputes")):
                    raise KBError("stale_relation")
            entries.append(entry)
        return entries

    def _validate_payload(self, state, payload):
        sources = self._visible_refs(state, payload["sources"], current=True)
        targets = self._visible_refs(state, payload["targets"], current=True)
        scopes = {canonical(e["scope"]) for e in sources + targets}
        if len(scopes) != 1:
            raise KBError("relation_scope_mismatch")
        original_evidence = {canonical(row) for e in sources for row in e["meta"].get("evidence_refs", [])}
        target_evidence = {canonical(row) for e in targets for row in e["meta"].get("evidence_refs", [])}
        if not original_evidence.issubset(target_evidence):
            raise KBError("relation_evidence_missing")
        # Match the resolver: only the reviewed source revision has outgoing edges.
        graph = {(source, route["source_revision"]): [(r["id"], r["revision"]) for r in route["targets"]]
                 for source, route in state.get("routes", {}).items()}
        for source in payload["sources"]:
            graph[(source["id"], source["revision"])] = [(r["id"], r["revision"]) for r in payload["targets"]]
        def visit(node, active, done):
            if node in active:
                raise KBError("relation_cycle")
            if node in done:
                return
            active.add(node)
            for child in graph.get(node, []):
                visit(child, active, done)
            active.remove(node); done.add(node)
        done = set()
        for node in graph:
            visit(node, set(), done)
        # Validate every ancestor before committing. A new local edge must not
        # make an existing old-ID entry exceed the reader's traversal bounds.
        for root in graph:
            seen, pending = {}, [(root, 0)]
            while pending:
                node, depth = pending.pop()
                if depth > 64:
                    raise KBError("relation_limit")
                if seen.get(node, -1) >= depth:
                    continue
                seen[node] = depth
                if len(seen) > 256:
                    raise KBError("relation_limit")
                pending.extend((child, depth + 1) for child in graph.get(node, []))
        return sources, targets

    def _current_reviews(self, state, proposal_id, reviews):
        latest = {}
        for row in reviews.values():
            if row["proposal_id"] == proposal_id:
                latest[row["reviewer"]] = row
        return {name: row for name, row in latest.items()
                if row["control_checkpoint"] == state["control_checkpoint"]
                and row["policy_revision"] == state["policy"]["revision"]
                and state["policy"]["profiles"].get(name, {}).get("active")
                and state["policy"]["profiles"].get(name, {}).get("review")}

    def propose(self, change_id, candidate_revision, kind, sources, targets, reason, questions):
        request_id(change_id); request_id(candidate_revision)
        sources, targets = _references(sources), _references(targets)
        text(reason, 4000, True)
        if (kind == "split" and (len(sources) != 1 or len(targets) < 2)
                or kind == "merge" and (len(sources) < 2 or len(targets) != 1)
                or kind not in {"split", "merge"}):
            raise KBError("invalid_relation_shape")
        if {r["id"] for r in sources}.intersection(r["id"] for r in targets):
            raise KBError("relation_cycle")
        if not isinstance(questions, list) or not 1 <= len(questions) <= 100:
            raise KBError("regression_questions_required")
        cleaned = []
        target_ids = {r["id"] for r in targets}
        for q in questions:
            if not isinstance(q, dict) or set(q) != {"query", "expected_ids"}:
                raise KBError("invalid_regression_question")
            text(q["query"], 1000, True)
            if not isinstance(q["expected_ids"], list) or not q["expected_ids"] or not set(q["expected_ids"]).issubset(target_ids):
                raise KBError("invalid_regression_targets")
            cleaned.append({"query": q["query"], "expected_ids": sorted(set(q["expected_ids"]))})
        payload = {"kind": kind, "sources": sources, "targets": targets, "reason": reason, "questions": cleaned}
        with self.store.locked():
            state = self.service._state(); self.service._profile(state, "write")
            self._visible_refs(state, sources + targets)
            scope = state["entries"][(sources[0]["id"], sources[0]["revision"])]["scope"]
            proposal_id = self.service._key("relation", scope["space"], change_id, candidate_revision)
            proposals, _, _ = self._journal(state)
            payload_digest = digest(canonical(payload))
            if proposal_id in proposals:
                if proposals[proposal_id]["payload_digest"] != payload_digest:
                    raise KBError("idempotency_conflict")
                return self._status(state, proposal_id)
            self._validate_payload(state, payload)
            self.store.append({"type": "relation_proposal", "proposal_id": proposal_id,
                "payload": payload, "payload_digest": payload_digest, "author": self.service.context.caller,
                "scope": scope, "change_id": change_id, "candidate_revision": candidate_revision})
            return self._status(self.service._state(), proposal_id)

    def review(self, proposal_id, decision, explanation):
        """Trusted reviewer operation, deliberately absent from external dispatch."""
        if decision not in {"approved", "rejected"}:
            raise KBError("invalid_review_decision")
        text(explanation, 4000, True)
        with self.store.locked():
            state = self.service._state(); self.service._profile(state, "review")
            proposals, reviews, applied = self._journal(state)
            proposal = proposals.get(proposal_id)
            if not proposal:
                raise KBError("unavailable")
            self._visible_refs(state, proposal["payload"]["sources"] + proposal["payload"]["targets"])
            if self.service.context.caller == proposal["author"]:
                raise KBError("independent_reviewer_required")
            if proposal_id in applied:
                return applied[proposal_id]
            _, targets = self._validate_payload(state, proposal["payload"])
            from agent_knowledge.search.index import build_segment, query_segments
            segment = build_segment(targets)
            allowed = {(entry["id"], entry["revision"]) for entry in targets}
            checks, missing = [], []
            for q in proposal["payload"]["questions"]:
                hits = query_segments([segment], q["query"], allowed, limit=len(targets))
                missing.append(sorted(set(q["expected_ids"]) - {h["id"] for h in hits}))
                checks.append(not missing[-1])
            if decision == "approved" and not all(checks):
                raise KBError("relation_regression_failed")
            binding = {"proposal_id": proposal_id, "payload_digest": proposal["payload_digest"],
                "reviewer": self.service.context.caller, "decision": decision, "explanation": explanation,
                "control_checkpoint": state["control_checkpoint"], "policy_revision": state["policy"]["revision"],
                "question_results": checks, "missing_expected_ids": missing}
            previous = next((row for row in reversed(list(reviews.values()))
                if row["proposal_id"] == proposal_id and row["reviewer"] == self.service.context.caller), None)
            if previous and all(previous.get(key) == value for key, value in binding.items()):
                return {key: copy.deepcopy(previous[key]) for key in
                        ("review_id", "decision", "question_results", "missing_expected_ids")}
            binding["previous_review_id"] = previous["review_id"] if previous else None
            review_id = digest(canonical(binding))
            _, reviews, _ = self._journal(state)
            if review_id not in reviews:
                self.store.append({"type": "relation_review", "review_id": review_id, **binding})
            return {"review_id": review_id, "decision": decision, "question_results": checks,
                    "missing_expected_ids": missing}

    def apply(self, proposal_id, review_id):
        with self.store.locked():
            state = self.service._state(); self.service._profile(state, "write")
            proposals, reviews, applied = self._journal(state)
            proposal = proposals.get(proposal_id)
            if not proposal:
                raise KBError("unavailable")
            payload = proposal["payload"]
            self._visible_refs(state, payload["sources"] + payload["targets"])
            if proposal_id in applied:
                if applied[proposal_id]["review_id"] != review_id:
                    raise KBError("idempotency_conflict")
                return applied[proposal_id]
            review = reviews.get(review_id)
            current_reviews = self._current_reviews(state, proposal_id, reviews)
            reviewer_profile = state["policy"]["profiles"].get(review.get("reviewer"), {}) if review else {}
            if (not review or review["proposal_id"] != proposal_id or review["decision"] != "approved"
                    or review["payload_digest"] != proposal["payload_digest"]
                    or review["control_checkpoint"] != state["control_checkpoint"]
                    or review["policy_revision"] != state["policy"]["revision"]
                    or not reviewer_profile.get("active") or not reviewer_profile.get("review")
                    or current_reviews.get(review["reviewer"], {}).get("review_id") != review_id
                    or any(row["decision"] == "rejected" for row in current_reviews.values())):
                raise KBError("stale_relation_review")
            self._validate_payload(state, payload)
            self.store.append({"type": "relation_apply", "proposal_id": proposal_id, "review_id": review_id,
                "kind": payload["kind"], "sources": payload["sources"], "targets": payload["targets"], "reason": payload["reason"]})
            return self._journal(self.service._state())[2][proposal_id]

    def _status(self, state, proposal_id):
        proposals, reviews, applied = self._journal(state)
        proposal = proposals.get(proposal_id)
        if not proposal:
            raise KBError("unavailable")
        self._visible_refs(state, proposal["payload"]["sources"] + proposal["payload"]["targets"])
        current_reviews = self._current_reviews(state, proposal_id, reviews)
        current_ids = {row["review_id"] for row in current_reviews.values()}
        rejected = any(row["decision"] == "rejected" for row in current_reviews.values())
        try:
            self._validate_payload(state, proposal["payload"])
            payload_current = True
        except KBError:
            payload_current = False
        result = {"proposal_id": proposal_id, "payload": copy.deepcopy(proposal["payload"]), "state": "pending_review",
            "reviews": [{"review_id": key, "decision": row["decision"], "current": key in current_ids,
                         "usable": key in current_ids and row["decision"] == "approved" and not rejected and payload_current}
                        for key, row in reviews.items() if row["proposal_id"] == proposal_id]}
        if rejected and payload_current:
            result["state"] = "rejected"
        elif any(row["usable"] for row in result["reviews"]):
            result["state"] = "approved"
        if proposal_id in applied:
            result.update(applied[proposal_id])
        return result

    def status(self, proposal_id):
        state = self.service._state(); self.service._profile(state)
        return self._status(state, proposal_id)

    def duplicates(self, limit=20):
        """Exact content/condition candidates only; never silently merges evidence."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise KBError("invalid_limit")
        state = self.service._state(); self.service._profile(state)
        groups = {}
        for eid, heads in state["heads"].items():
            if eid in state.get("routes", {}) or len(heads) != 1:
                continue
            revision = next(iter(heads)); entry = state["entries"][(eid, revision)]
            if not self.service._visible(state, entry):
                continue
            meta = {k: v for k, v in entry["meta"].items() if k not in {"evidence_refs", "aliases", "legacy", "updated", "updated_at"}}
            key = digest(canonical({"scope": entry["scope"], "body": entry["body"], "meta": meta}))
            groups.setdefault(key, []).append({"id": eid, "revision": revision,
                "evidence_sources": sorted({e["source_id"] for e in entry["meta"]["evidence_refs"]})})
        all_groups = [refs for _, refs in sorted(groups.items()) if len(refs) > 1]
        return {"groups": all_groups[:limit], "more": len(all_groups) > limit, "state": "candidates_only",
                "independent_evidence_preserved": True}
