"""Durable local review calls and atomic publication of exact source snapshots."""
from __future__ import annotations

import copy
import uuid

from agent_knowledge.catalog.review_contract import (SCHEMA, ReviewDecision, checked_backend, checked_decision,
                                   current_policy, policy_digest)
from agent_knowledge.catalog.snapshot import baseline, build_packet
from agent_knowledge.storage.safeio import KBError, canonical, check_local, digest
from agent_knowledge.usage.contract import identifier, require


class Publications:
    def __init__(self, catalog, policy_provider, backend=None):
        require(callable(policy_provider), "trusted_review_policy_required")
        self.catalog, self.service, self.store = catalog, catalog.service, catalog.store
        self.policy_provider, self.backend = policy_provider, backend

    def _load(self):
        state, cat = self.catalog._state()
        require(not state["snapshot"]["incomplete"], "current_state_unavailable")
        # Retained partial transactions must not be silently bypassed by retries.
        for name in ("objects", "manifests"):
            folder = check_local(self.store.root / name, must_exist=False)
            if folder.exists():
                for path in folder.iterdir():
                    check_local(path)
                    require(path.is_file() and path.relative_to(self.store.root).as_posix()
                            in self.store._dependencies, "incomplete_publication_storage")
        policy = current_policy(self.service, self.policy_provider, state)
        log = {"proposals": {}, "claims": {}, "decisions": {}, "head": {},
               "published": {}, "operations": {}, "polls": [], "conflicts": {}, "active": None}
        for row in state["snapshot"]["events"]:
            raw = row["event"]
            if not raw["type"].startswith("publication_"):
                continue
            item = {k: v for k, v in raw.items() if k != "_objects"}
            require(item.get("schema") == SCHEMA, "publication_integrity")
            kind = item["type"]
            if kind == "publication_decision":
                call = item["call_id"]
                require(call in log["claims"] and call not in log["decisions"], "publication_integrity")
                require(item["receipt"]["call_id"] == call and
                        item["receipt"]["packet_digest"] == log["claims"][call]["packet_digest"],
                        "publication_integrity")
                log["decisions"][call] = item["receipt"]
                continue
            op = identifier(item["operation_id"])
            require(op not in log["operations"], "publication_integrity")
            log["operations"][op] = item
            if kind == "publication_proposal":
                require(digest(canonical(item["packet"])) == item["packet_digest"], "publication_integrity")
                log["proposals"][op] = item
            elif kind == "publication_poll":
                require(item["call_id"] in log["claims"], "publication_integrity")
                log["polls"].append(item)
            elif kind == "publication_conflict":
                call = item["call_id"]
                require(call in log["decisions"] and call not in log["conflicts"] and
                        digest(canonical(log["decisions"][call])) == item["previous_receipt_digest"],
                        "publication_integrity")
                log["conflicts"][call] = item
            elif kind == "publication_claim":
                proposal = log["proposals"].get(item["proposal_id"])
                require(proposal is not None and proposal["packet_digest"] == item["packet_digest"],
                        "publication_integrity")
                log["claims"][op] = item
                log["head"][item["proposal_id"]] = op
            elif kind == "publication_activate":
                require(item["publication_revision"] == digest(canonical(
                    {k: v for k, v in item.items() if k != "publication_revision"})),
                    "publication_integrity")
                proposal = log["proposals"].get(item["proposal_id"])
                receipt = log["decisions"].get(item["review_id"])
                require(proposal is not None and receipt is not None and receipt["decision"] == "approved"
                        and proposal["packet_digest"] == item["packet_digest"] == receipt["packet_digest"],
                        "publication_integrity")
                require(item["source_generation"] == proposal["packet"]["baseline"]["source_generation"]
                        and item["scope_projects"] == proposal["packet"]["scope_projects"],
                        "publication_integrity")
                require(item.get("maintenance") == proposal["packet"].get("maintenance"), "publication_integrity")
                require(item["proposal_id"] not in log["published"], "publication_integrity")
                log["published"][item["proposal_id"]] = item
                log["active"] = item
            else:
                raise KBError("publication_integrity")
        require(len(log["operations"]) + len(log["decisions"]) <= 4096, "publication_capacity")
        return state, cat, policy, log

    @staticmethod
    def _cap_check(log, value=None):
        # Every claim keeps capacity for its first decision and a later conflict.
        # Ordinary proposals/polls/publications may not consume those slots.
        kind = value.get("type") if value else None
        pending = len(set(log["claims"]) - set(log["decisions"]))
        conflict_slots = len(set(log["claims"]) - set(log["conflicts"]))
        extra = 2 if kind == "publication_claim" else -1 if kind in {
            "publication_decision", "publication_conflict"} else 0
        require(len(log["operations"]) + len(log["decisions"]) + 1 +
                pending + conflict_slots + extra <= 4096, "publication_capacity")

    def _append(self, value, log):
        self._cap_check(log, value)
        self.store.append(dict(schema=SCHEMA, **value))

    @staticmethod
    def _active(log):
        return log["active"]["publication_revision"] if log["active"] else None

    def _proposal(self, proposal_id, state, cat, policy, log):
        identifier(proposal_id)
        proposal = log["proposals"].get(proposal_id)
        require(proposal is not None, "unavailable")
        packet = proposal["packet"]
        require(set(packet["scope_projects"]) <= set(policy.projects), "unavailable")
        for obj in packet["objects"]:
            self.catalog._lookup(state, cat, obj["kind"], obj["id"], obj["revision"])
        for entry in packet["knowledge"]:
            ref = {"knowledge_space": packet["knowledge_space"], "id": entry["id"],
                   "revision": entry["revision"]}
            self.catalog._entry(state, cat, ref)
            require(entry["scope"]["project"] in policy.projects and
                    all(state["entries"][(entry["id"], rev)]["scope"]["project"] in policy.projects
                        for rev in state["heads"].get(entry["id"], [])), "unavailable")
        return proposal

    def _fresh(self, proposal, state, cat, policy, log):
        expected = proposal["packet"]["baseline"]
        now = baseline(state, cat, self._active(log))
        return (proposal["packet"]["policy_digest"] == policy_digest(policy) and
                all(now[k] == v for k, v in expected.items() if k != "source_generation"))

    def _status(self, proposal, state, cat, policy, log):
        pid = proposal["operation_id"]
        result = {"proposal_id": pid, "packet_digest": proposal["packet_digest"],
                  "reserved_calls": len(log["claims"]),
                  "unresolved_calls": len(set(log["claims"]) - set(log["decisions"])),
                  "query_calls": len(log["polls"]), "budget_account_id": policy.store_id,
                  "accounting": "invocation_reservations", "network_sent": False}
        if pid in log["published"]:
            published = log["published"][pid]
            if published["review_id"] in log["conflicts"]:
                return dict(result, state="review_conflict", review_id=published["review_id"])
            return dict(result, state="published", publication_revision=published["publication_revision"],
                        publication_operation_id=published["operation_id"])
        if not self._fresh(proposal, state, cat, policy, log):
            return dict(result, state="stale")
        call = log["head"].get(pid)
        if call is None:
            return dict(result, state="awaiting_reviewer" if self.backend is None else "awaiting_review")
        receipt = log["decisions"].get(call)
        state_name = ("review_conflict" if call in log["conflicts"] else
                      receipt["decision"] if receipt else "review_pending")
        return dict(result, state=state_name, review_id=call)

    def _call_status(self, call_id, proposal, state, cat, policy, log):
        result = self._status(proposal, state, cat, policy, log)
        receipt = log["decisions"].get(call_id)
        call_state = ("review_conflict" if call_id in log["conflicts"] else
                      receipt["decision"] if receipt else "review_pending")
        return dict(result, call_id=call_id, call_state=call_state,
                    proposal_state=result["state"],
                    latest_review_id=log["head"].get(proposal["operation_id"]))

    def propose(self, proposal_id, *, reason, questions):
        identifier(proposal_id)
        fingerprint = digest(canonical({"action": "propose", "reason": reason, "questions": questions}))
        with self.store.locked():
            state, cat, policy, log = self._load()
            old = log["operations"].get(proposal_id)
            if old:
                require(old["type"] == "publication_proposal" and old["fingerprint"] == fingerprint, "id_conflict")
                proposal = self._proposal(proposal_id, state, cat, policy, log)
                return self._status(proposal, state, cat, policy, log)
            packet = build_packet(self.catalog, state, cat, policy, self._active(log), reason, questions)
            value = {"type": "publication_proposal", "operation_id": proposal_id,
                     "fingerprint": fingerprint, "packet": packet, "packet_digest": digest(canonical(packet))}
            self._append(value, log)
            return {"state": "proposed", "proposal_id": proposal_id, "packet_digest": value["packet_digest"]}

    def packet(self, proposal_id):
        with self.store.locked():
            state, cat, policy, log = self._load()
            proposal = self._proposal(proposal_id, state, cat, policy, log)
            require(self._fresh(proposal, state, cat, policy, log), "stale_proposal")
            return copy.deepcopy(proposal["packet"])

    def status(self, proposal_id):
        with self.store.locked():
            state, cat, policy, log = self._load()
            proposal = self._proposal(proposal_id, state, cat, policy, log)
            return self._status(proposal, state, cat, policy, log)

    def review(self, call_id, proposal_id):
        identifier(call_id)
        identifier(proposal_id)
        fingerprint = digest(canonical({"action": "review", "proposal_id": proposal_id}))
        with self.store.locked():
            state, cat, policy, log = self._load()
            proposal = self._proposal(proposal_id, state, cat, policy, log)
            old = log["operations"].get(call_id)
            if old:
                require(old["type"] == "publication_claim" and old["fingerprint"] == fingerprint, "id_conflict")
                replay = True
            else:
                require(proposal_id not in log["published"], "already_published")
                require(self._fresh(proposal, state, cat, policy, log), "stale_proposal")
                backend = checked_backend(self.backend, policy)
                if backend is None:
                    return self._status(proposal, state, cat, policy, log)
                head = log["head"].get(proposal_id)
                require(head is None or head in log["decisions"], "review_in_flight")
                require(len(log["claims"]) < policy.max_calls, "review_budget")
                require(len(set(log["claims"]) - set(log["decisions"])) < policy.max_pending,
                        "review_concurrency_budget")
                packet_bytes = len(canonical(proposal["packet"]))
                require(sum(c["input_bytes"] for c in log["claims"].values()) + packet_bytes <=
                        policy.max_total_input_bytes, "review_input_budget")
                value = {"type": "publication_claim", "operation_id": call_id,
                    "fingerprint": fingerprint, "proposal_id": proposal_id,
                    "packet_digest": proposal["packet_digest"], "policy_digest": policy_digest(policy),
                    "input_bytes": packet_bytes}
                # If the durable claim acknowledgement is lost, do not dispatch.
                self._append(value, log)
                replay = False
                packet = copy.deepcopy(proposal["packet"])
        if replay:
            return self.query(call_id)
        try:
            value = backend.submit(call_id, packet)
        except Exception:
            # No retries and no sensitive exception text in persisted records.
            return self._unknown(call_id)
        return self._collect(call_id, value)

    def _unknown(self, call_id):
        with self.store.locked():
            state, cat, policy, log = self._load()
            claim = log["claims"][call_id]
            proposal = self._proposal(claim["proposal_id"], state, cat, policy, log)
            result = self._call_status(call_id, proposal, state, cat, policy, log)
            return dict(result, state="execution_unknown", query_state="execution_unknown",
                        review_id=call_id)

    def query(self, call_id):
        identifier(call_id)
        with self.store.locked():
            state, cat, policy, log = self._load()
            claim = log["claims"].get(call_id)
            require(claim is not None, "unavailable")
            proposal = self._proposal(claim["proposal_id"], state, cat, policy, log)
            require(claim["policy_digest"] == policy_digest(policy), "stale_review_authority")
            if call_id in log["decisions"]:
                return self._call_status(call_id, proposal, state, cat, policy, log)
            backend = checked_backend(self.backend, policy)
            if backend is None:
                return dict(self._call_status(call_id, proposal, state, cat, policy, log),
                            query_state="execution_unknown")
            require(len(log["polls"]) < policy.max_queries, "review_query_budget")
            self._append({"type": "publication_poll", "operation_id": str(uuid.uuid4()),
                          "call_id": call_id}, log)
        try:
            value = backend.query(call_id)
        except Exception:
            return self._unknown(call_id)
        return self._collect(call_id, value)

    def _collect(self, call_id, value):
        with self.store.locked():
            state, cat, policy, log = self._load()
            claim = log["claims"][call_id]
            proposal = self._proposal(claim["proposal_id"], state, cat, policy, log)
            require(claim["policy_digest"] == policy_digest(policy), "stale_review_authority")
            checked_backend(self.backend, policy)
            if value is None:
                return self._call_status(call_id, proposal, state, cat, policy, log)
            receipt = checked_decision(value, call_id, claim["packet_digest"], policy)
            old = log["decisions"].get(call_id)
            if old is not None and old != receipt:
                if call_id not in log["conflicts"]:
                    self._append({"type": "publication_conflict", "operation_id": str(uuid.uuid4()),
                        "call_id": call_id, "previous_receipt_digest": digest(canonical(old)),
                        "incoming_receipt_digest": digest(canonical(receipt))}, log)
                raise KBError("review_conflict")
            if old is None:
                self._append({"type": "publication_decision", "call_id": call_id, "receipt": receipt}, log)
                log["decisions"][call_id] = receipt
            return self._call_status(call_id, proposal, state, cat, policy, log)

    def publish(self, operation_id, proposal_id, review_id):
        for value in (operation_id, proposal_id, review_id):
            identifier(value)
        fingerprint = digest(canonical({"action": "publish", "proposal_id": proposal_id, "review_id": review_id}))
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
            receipt = log["decisions"].get(review_id)
            require(review_id not in log["conflicts"], "review_conflict")
            require(receipt is not None and receipt["decision"] == "approved", "review_not_approved")
            require(policy.publisher == self.service.context.caller and
                    policy.publish_grant_revision is not None, "publication_grant_required")
            checked_decision(ReviewDecision(**receipt), review_id, proposal["packet_digest"], policy)
            require(log["claims"][review_id]["policy_digest"] == policy_digest(policy), "stale_review_authority")
            # Recompute every graph, dependency, query and input-budget check
            # against today's state; only the Store source generation may differ.
            verified = build_packet(self.catalog, state, cat, policy, self._active(log),
                                    proposal["packet"]["reason"], proposal["packet"]["questions"])
            verified["baseline"]["source_generation"] = proposal["packet"]["baseline"]["source_generation"]
            require(digest(canonical(verified)) == proposal["packet_digest"], "stale_proposal")
            publication = {"type": "publication_activate", "schema": SCHEMA, "operation_id": operation_id,
                "fingerprint": fingerprint, "proposal_id": proposal_id, "review_id": review_id,
                "packet_digest": proposal["packet_digest"],
                "source_generation": proposal["packet"]["baseline"]["source_generation"],
                "scope_projects": proposal["packet"]["scope_projects"]}
            publication["publication_revision"] = digest(canonical(publication))
            # A single durable marker activates the entire exact snapshot.
            self._append({k: v for k, v in publication.items() if k != "schema"}, log)
            return {"state": "published", "proposal_id": proposal_id,
                    "publication_revision": publication["publication_revision"],
                    "publication_operation_id": operation_id}
