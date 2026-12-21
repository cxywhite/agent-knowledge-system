"""Pure, set-based usage projection for adapter-bound local event envelopes.

The trusted adapter must mint delivery/outcome events and bind actor identity;
an event checksum is integrity, not authentication. No request can grant trust.
All lists are sorted, history is retained, and inputs are detached by validation.
Version rows overlap and must never be added to obtain leaf/task totals.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from agent_knowledge.usage import contract
from agent_knowledge.storage.safeio import KBError, canonical, digest

SCHEMA = "knowledge-usage-projection/2"
STATES = ("accepted", "effective", "unlinked", "pending_reference", "rejected",
          "conflicted", "retracted", "superseded", "discarded")


def _policy(value):
    contract.shape(value, {"node_id", "owner_actor_id", "maintenance_actor_ids",
                           "control_checkpoint"})
    contract.identifier(value["node_id"])
    contract.identifier(value["owner_actor_id"])
    contract.sha(value["control_checkpoint"])
    contract.require(type(value["maintenance_actor_ids"]) is list, "invalid_policy")
    for actor in value["maintenance_actor_ids"]:
        contract.identifier(actor)
    return dict(value, maintenance_actor_ids=sorted(set(value["maintenance_actor_ids"])))


def _state_counts(ids, states):
    counts = Counter(states[eid]["state"] for eid in ids)
    return {state: counts[state] for state in STATES}


def project(events, policy):
    """Project a complete event set, never an arrival-order delta.

    Invalid envelopes/policy or a reused event ID with changed content raise
    KBError. Valid but unauthorized/inconsistent events remain in event_states.
    The revision hashes normalized policy and the distinct validated envelopes.
    Pending cycles remain pending; no recursive graph traversal is used.
    """
    policy = _policy(policy)
    records = {}
    for value in events:
        event = contract.validate_event(value)
        eid = event["event_id"]
        if eid in records and records[eid] != event:
            raise KBError("event_id_collision")
        records[eid] = event
    records = dict(sorted(records.items()))
    states, task_of, adoptions, roots = {}, {}, {}, {}
    maintenance = set(policy["maintenance_actor_ids"])

    def mark(eid, state, reason):
        states[eid] = {"state": state, "reason": reason}

    def reference(eid, ref, kinds):
        target = records.get(ref)
        if target is None:
            mark(eid, "pending_reference", "missing_reference")
        elif target["node_id"] != policy["node_id"]:
            mark(eid, "rejected", "node_mismatch")
        elif target["kind"] not in kinds:
            mark(eid, "rejected", "reference_kind_mismatch")
        else:
            return target
        return None

    def task(eid, task_id, actor=None):
        task_of[eid] = task_id
        target = reference(eid, task_id, {"task"})
        if target and actor is not None and target["actor_id"] != actor:
            mark(eid, "rejected", "actor_mismatch")
            return None
        return target

    def delivered(eid, payload, owner):
        receipt_id = payload["delivery_receipt_id"]
        if receipt_id is None:
            return "unlinked"
        receipt = reference(eid, receipt_id, {"delivery"})
        if receipt is None:
            return None
        rp = receipt["payload"]
        if receipt["actor_id"] != owner:
            mark(eid, "rejected", "actor_mismatch")
        elif rp["task_id"] != payload["task_id"]:
            mark(eid, "rejected", "task_mismatch")
        elif (rp["knowledge_id"], rp["knowledge_revision"]) != (
                payload["knowledge_id"], payload["knowledge_revision"]):
            mark(eid, "rejected", "knowledge_mismatch")
        elif rp["navigation_id"] != payload["navigation_id"]:
            mark(eid, "rejected", "navigation_mismatch")
        elif states[receipt_id]["state"] != "accepted":
            mark(eid, "pending_reference" if states[receipt_id]["state"] ==
                 "pending_reference" else "rejected", "invalid_delivery")
        else:
            return "effective"
        return None

    for eid, event in records.items():
        if event["node_id"] != policy["node_id"]:
            mark(eid, "rejected", "node_mismatch")
        elif event["kind"] == "task":
            task_of[eid] = eid
            mark(eid, "accepted", "task_registered")

    for eid, event in records.items():
        if eid in states or event["kind"] not in {"search", "delivery"}:
            continue
        registered = task(eid, event["payload"]["task_id"], event["actor_id"])
        if registered:
            if not registered["payload"]["retrieval_requested"]:
                mark(eid, "rejected", "retrieval_not_requested")
            else:
                mark(eid, "accepted", "recorded")

    for eid, event in records.items():
        if eid in states or event["kind"] != "adoption":
            continue
        payload = event["payload"]
        target = task(eid, payload["task_id"], event["actor_id"])
        if target:
            status = delivered(eid, payload, target["actor_id"])
            if status:
                adoptions[eid], roots[eid] = payload, eid
                mark(eid, status, "self_report" if status == "unlinked" else "verified_delivery")

    # Validate correction ancestry iteratively. A pending/invalid correction
    # cannot suppress a valid target; a valid correction never revives it later.
    remaining = {eid for eid, event in records.items()
                 if eid not in states and event["kind"] == "correction"}
    while remaining:
        progressed = False
        for eid in sorted(remaining):
            event = records[eid]
            target_id = event["payload"]["target_event_id"]
            replacement = event["payload"]["replacement"]
            task_of[eid] = replacement["task_id"]
            target = reference(eid, target_id, {"adoption", "correction"})
            if target:
                original = (target["payload"] if target["kind"] == "adoption"
                            else target["payload"]["replacement"])
                if target_id in task_of:
                    task_of[eid] = task_of[target_id]
                if event["actor_id"] not in {target["actor_id"]} | maintenance:
                    mark(eid, "rejected", "unauthorized_correction")
                elif replacement["task_id"] != original["task_id"]:
                    mark(eid, "rejected", "task_mismatch")
                elif target_id in remaining:
                    continue
                elif target_id not in adoptions:
                    pending = states[target_id]["state"] == "pending_reference"
                    mark(eid, "pending_reference" if pending else "rejected", "invalid_target")
                else:
                    owner = records[replacement["task_id"]]["actor_id"]
                    status = delivered(eid, replacement, owner)
                    if status:
                        adoptions[eid], roots[eid] = replacement, roots[target_id]
                        mark(eid, status, "self_report" if status == "unlinked" else "verified_delivery")
            remaining.remove(eid)
            progressed = True
        if not progressed:
            for eid in remaining:
                mark(eid, "pending_reference", "reference_cycle")
            break

    retracted = set()
    for eid, event in records.items():
        if eid in states or event["kind"] != "retraction":
            continue
        target_id = event["payload"]["target_event_id"]
        target = reference(eid, target_id, {"adoption", "correction"})
        if target:
            if target_id in task_of:
                task_of[eid] = task_of[target_id]
            if event["actor_id"] not in {target["actor_id"]} | maintenance:
                mark(eid, "rejected", "unauthorized_retraction")
            else:
                retracted.add(target_id)
                mark(eid, "accepted", "retraction_recorded")

    groups = defaultdict(set)
    suppressed = set()
    for eid in adoptions:
        groups[roots[eid]].add(eid)
        if records[eid]["kind"] == "correction":
            suppressed.add(records[eid]["payload"]["target_event_id"])
    # Exact retractions change eligibility, not a maintenance decision's
    # candidate universe. Otherwise retracting the selected/discarded branch
    # would invalidate the decision and silently revive a discarded alternative.
    terminals = {root: members - suppressed for root, members in groups.items()}

    def possible_frontier(eid, root):
        candidates = set(records[eid]["payload"]["candidates"])
        if not candidates:
            mark(eid, "rejected", "empty_candidates")
            return False
        missing = False
        for candidate_id in sorted(candidates):
            candidate = records.get(candidate_id)
            if candidate is None:
                missing = True
                continue
            if (candidate["node_id"] != policy["node_id"] or
                    candidate["kind"] not in {"adoption", "correction"}):
                mark(eid, "rejected", "invalid_candidate")
                return False
            if candidate_id not in adoptions:
                if states[candidate_id]["state"] == "pending_reference":
                    missing = True
                    continue
                mark(eid, "rejected", "invalid_candidate")
                return False
            if roots[candidate_id] != root:
                mark(eid, "rejected", "candidate_root_mismatch")
                return False
            # Valid correction ancestry is acyclic. A candidate and its
            # predecessor cannot both have been terminal in any event subset.
            ancestor = candidate_id
            while records[ancestor]["kind"] == "correction":
                ancestor = records[ancestor]["payload"]["target_event_id"]
                if ancestor in candidates:
                    mark(eid, "rejected", "candidate_ancestor_conflict")
                    return False
        if missing:
            mark(eid, "pending_reference", "missing_candidate")
            return False
        return True

    # A newer decision must explicitly name all decisions it supersedes. Old
    # nonempty same-root antichains are possible earlier frontiers. The event
    # contract proves no arrival snapshot, so they are labeled possible stale
    # scoped decisions, never asserted to have covered an observed past state.
    resolutions = {eid for eid, event in records.items()
                   if eid not in states and event["kind"] == "resolution"}
    structural, current, ancestors = set(), set(), {}
    remaining = set(resolutions)
    while remaining:
        progressed = False
        for eid in sorted(remaining):
            event, blocked = records[eid], False
            payload = event["payload"]
            root = payload["root_event_id"]
            target = reference(eid, root, {"adoption"})
            if target:
                task_of[eid] = target["payload"]["task_id"]
                if event["actor_id"] not in maintenance:
                    mark(eid, "rejected", "unauthorized_resolution")
                elif root not in groups:
                    pending = states[root]["state"] == "pending_reference"
                    mark(eid, "pending_reference" if pending else "rejected", "invalid_root")
                elif possible_frontier(eid, root):
                    valid = True
                    for prior in payload["supersedes"]:
                        previous = reference(eid, prior, {"resolution"})
                        if previous is None:
                            valid = False
                            break
                        if (previous["payload"]["root_event_id"] != root or
                                previous["actor_id"] not in maintenance):
                            mark(eid, "rejected", "invalid_supersedes")
                            valid = False
                            break
                        if prior in remaining:
                            blocked = True
                        elif prior not in structural:
                            mark(eid, "pending_reference" if states[prior]["state"] ==
                                 "pending_reference" else "rejected", "invalid_supersedes")
                            valid = False
                            break
                    if valid and blocked:
                        continue
                    if valid:
                        structural.add(eid)
                        ancestors[eid] = set(payload["supersedes"])
                        for prior in payload["supersedes"]:
                            ancestors[eid].update(ancestors[prior])
                        if set(payload["candidates"]) != terminals[root]:
                            mark(eid, "conflicted", "possible_stale_resolution")
                        else:
                            current.add(eid)
                            mark(eid, "accepted", "resolution_recorded")
            remaining.remove(eid)
            progressed = True
        if not progressed:
            for eid in remaining:
                mark(eid, "pending_reference", "reference_cycle")
            break

    # Every historically possible decision remains a competing head until
    # explicitly superseded, including one whose candidate frontier is stale.
    replaced_decisions = set().union(*(ancestors[eid] for eid in structural)) if structural else set()
    decisions = defaultdict(set)
    for eid in structural:
        if eid in replaced_decisions:
            mark(eid, "superseded", "explicit_resolution_successor")
        else:
            decisions[records[eid]["payload"]["root_event_id"]].add(eid)

    conflicted_roots = set()
    for root, members in groups.items():
        final = terminals[root]
        choices = decisions[root]
        semantic_leaves = {canonical(adoptions[eid]) for eid in final - retracted}
        # A possible earlier scoped decision needs fresh authority on the
        # current frontier, even if the replacements are semantically identical.
        stale_decision = bool(choices) and not (choices & current)
        conflict = len(choices) > 1 or stale_decision or (len(semantic_leaves) > 1 and not choices)
        selected = None
        if len(choices) == 1 and not stale_decision:
            selected = records[next(iter(choices))]["payload"]["selection"]
        if conflict:
            conflicted_roots.add(root)
            for decision in choices:
                mark(decision, "conflicted", "concurrent_resolutions" if len(choices) > 1
                     else "possible_stale_resolution")
        for eid in members:
            if eid in retracted:
                mark(eid, "retracted", "exact_retraction")
            elif conflict:
                mark(eid, "conflicted", "concurrent_resolutions" if len(choices) > 1
                     else "possible_stale_resolution" if stale_decision else "competing_replacements")
            elif eid in suppressed:
                mark(eid, "superseded", "valid_correction")
            elif choices and eid != selected:
                mark(eid, "discarded", "resolution_selection")
            # Otherwise preserve effective/unlinked from delivery validation.

    for eid, event in records.items():
        if eid in states or event["kind"] != "assessment":
            continue
        payload = event["payload"]
        if not task(eid, payload["task_id"], event["actor_id"]):
            continue
        receipt_id = payload["delivery_receipt_id"]
        if receipt_id is not None:
            receipt = reference(eid, receipt_id, {"delivery"})
            if receipt is None:
                continue
            if receipt["actor_id"] != event["actor_id"]:
                mark(eid, "rejected", "actor_mismatch")
                continue
            if receipt["payload"]["task_id"] != payload["task_id"]:
                mark(eid, "rejected", "task_mismatch")
                continue
            if states[receipt_id]["state"] != "accepted":
                mark(eid, "pending_reference" if states[receipt_id]["state"] ==
                     "pending_reference" else "rejected", "invalid_delivery")
                continue
        mark(eid, "accepted", "self_report")

    # Result evidence is independent of whether its adoption is still effective.
    evidence_events = defaultdict(list)
    for eid, event in records.items():
        if eid in states or event["kind"] != "outcome":
            continue
        payload = event["payload"]
        if not task(eid, payload["task_id"], event["actor_id"]):
            continue
        adoption_id = payload["adoption_event_id"]
        if adoption_id is not None:
            target = reference(eid, adoption_id, {"adoption", "correction"})
            if target is None:
                continue
            adopted = (target["payload"] if target["kind"] == "adoption"
                       else target["payload"]["replacement"])
            if any(payload[key] != adopted[key] for key in
                   ("task_id", "knowledge_id", "knowledge_revision")):
                mark(eid, "rejected", "outcome_reference_mismatch")
                continue
            if adoption_id not in adoptions:
                mark(eid, "pending_reference" if states[adoption_id]["state"] ==
                     "pending_reference" else "rejected", "invalid_adoption")
                continue
        evidence_events[payload["evidence_id"]].append(eid)
        mark(eid, "accepted", "trusted_adapter_evidence")

    consistent = {}
    outcome_groups = defaultdict(list)
    for evidence_id, ids in sorted(evidence_events.items()):
        signatures = {canonical(records[eid]["payload"]) for eid in ids}
        if len(signatures) > 1:
            for eid in ids:
                mark(eid, "conflicted", "evidence_id_mismatch")
        else:
            payload = records[ids[0]]["payload"]
            consistent[evidence_id] = payload
            # Different experiments may legitimately disagree. Only claims
            # about the same observation conflict; None is the aggregate
            # task/adoption group for channels without an observation ID.
            outcome_groups[(payload["task_id"], payload["adoption_event_id"],
                            payload["independent_observation_id"])].append(evidence_id)
    for evidence_ids in outcome_groups.values():
        values = {consistent[item]["outcome"] for item in evidence_ids}
        if {"succeeded", "failed"} <= values:
            for evidence_id in evidence_ids:
                for eid in evidence_events[evidence_id]:
                    mark(eid, "conflicted", "contradictory_outcomes")

    partition_tasks = defaultdict(set)
    for eid, event in records.items():
        if event["kind"] == "task" and states[eid]["state"] == "accepted":
            payload = event["payload"]
            partition_tasks[(payload["data_kind"], payload["window_id"])].add(eid)
    partitions = []
    for (data_kind, window_id), task_ids in sorted(partition_tasks.items()):
        ids = [eid for eid in records if task_of.get(eid) in task_ids]
        partitions.append(_partition(data_kind, window_id, task_ids, ids, records, states,
                                     adoptions, roots, conflicted_roots, evidence_events))
    revision = digest(canonical({"schema": SCHEMA, "policy": policy,
                                 "events": list(records.values())}))
    return {"schema": SCHEMA, "projection_revision": revision, "node_id": policy["node_id"],
            "control_checkpoint": policy["control_checkpoint"], "event_ids": list(records),
            "event_states": {eid: states[eid] for eid in records},
            "event_counts": _state_counts(records, states), "partitions": partitions}


def _partition(data_kind, window_id, task_ids, ids, records, states, adoptions,
               roots, conflicted_roots, evidence_events):
    accepted = lambda eid: states[eid]["state"] == "accepted"
    deliveries = [eid for eid in ids if records[eid]["kind"] == "delivery" and accepted(eid)]
    searches = [eid for eid in ids if records[eid]["kind"] == "search" and accepted(eid)]
    assessments = [eid for eid in ids if records[eid]["kind"] == "assessment" and accepted(eid)]
    effective = [eid for eid in ids if states[eid]["state"] == "effective"]
    feedback = {records[eid]["payload"]["task_id"] for eid in assessments}
    feedback.update(adoptions[eid]["task_id"] for eid in ids if eid in adoptions)
    reading_tasks = {records[eid]["payload"]["task_id"] for eid in deliveries}
    search_tasks = {records[eid]["payload"]["task_id"] for eid in searches}
    requested = {tid for tid in task_ids if records[tid]["payload"]["retrieval_requested"]}
    event_counts = _state_counts(ids, states)
    counts = {
        "tasks": len(task_ids), "retrieval_requested_tasks": len(requested),
        "not_requested_tasks": len(task_ids - requested), "search_tasks": len(search_tasks),
        "no_match_tasks": len({records[eid]["payload"]["task_id"] for eid in searches
                               if records[eid]["payload"]["match_status"] == "no_match"}),
        "reading_tasks": len(reading_tasks), "delivery_receipts": len(deliveries),
        "feedback_tasks": len(feedback), "no_feedback_tasks": len(task_ids - feedback),
        "reading_no_feedback_tasks": len(reading_tasks - feedback),
        "not_used_tasks": len({records[eid]["payload"]["task_id"] for eid in assessments
                               if records[eid]["payload"]["assessment"] == "not_used"}),
        "unknown_tasks": len({records[eid]["payload"]["task_id"] for eid in assessments
                              if records[eid]["payload"]["assessment"] == "unknown"}),
        "adopted_tasks": len({adoptions[eid]["task_id"] for eid in effective}),
        "adopted_task_knowledge_pairs": len({(adoptions[eid]["task_id"],
                                               adoptions[eid]["knowledge_id"]) for eid in effective}),
        "effective_adoption_events": len(effective),
        "unlinked_events": event_counts["unlinked"],
        "pending_events": event_counts["pending_reference"],
        "rejected_events": event_counts["rejected"], "conflicted_events": event_counts["conflicted"],
        "conflicted_adoption_groups": len({roots[eid] for eid in ids if eid in roots
                                             and roots[eid] in conflicted_roots}),
    }
    leaves, versions, navigation, classifications = {}, {}, {}, {}

    def row(table, key):
        return table.setdefault(key, {"reading_tasks": set(), "delivery_receipts": set(),
                                      "adopted_tasks": set()})

    def add(payload, receipt_id, adopted=False):
        rp = records[receipt_id]["payload"]
        tid, kid, revision = payload["task_id"], payload["knowledge_id"], payload["knowledge_revision"]
        rows = [row(leaves, (kid,)), row(versions, (kid, revision)),
                row(classifications, (rp["classification"]["ref"], rp["classification"]["version"]))]
        if rp["mode"] == "navigation":
            nav = rp["navigation"]
            rows.extend(row(navigation, (nav["tree_version"], nav["scope_revision"], node))
                        for node in nav["nodes"])
        for item in rows:
            if adopted:
                item["adopted_tasks"].add(tid)
            else:
                item["reading_tasks"].add(tid)
                item["delivery_receipts"].add(receipt_id)

    for eid in deliveries:
        add(records[eid]["payload"], eid)
    for eid in effective:
        add(adoptions[eid], adoptions[eid]["delivery_receipt_id"], True)

    def rows(table, names, nav=False):
        result = []
        for key, values in sorted(table.items()):
            item = dict(zip(names, key))
            item.update({name: len(value) for name, value in values.items()})
            if nav:
                item["successful_navigation_tasks"] = item.pop("adopted_tasks")
            result.append(item)
        return result

    outcomes = []
    for evidence_id, event_ids in sorted(evidence_events.items()):
        local = [eid for eid in event_ids if eid in ids]
        if not local:
            continue
        claims = {canonical(records[eid]["payload"]): records[eid]["payload"] for eid in event_ids}
        conflicted = any(states[eid]["state"] == "conflicted" for eid in event_ids)
        # Include all claims on an inconsistent ID, even across partitions, so
        # its contradictory binding is visible without choosing a first writer.
        outcomes.append({"evidence_id": evidence_id, "event_ids": sorted(event_ids),
                         "state": "conflicted" if conflicted else "accepted",
                         "reason": states[event_ids[0]]["reason"],
                         "claims": [claims[key] for key in sorted(claims)],
                         "effective_adoption": all(
                             claim["adoption_event_id"] is not None and
                             states[claim["adoption_event_id"]]["state"] == "effective"
                             for claim in claims.values())})
    good = [item for item in outcomes if item["state"] == "accepted"]
    for scope, per_adoption in (("task", False), ("adoption", True)):
        scoped = [item for item in good if
                  (item["claims"][0]["adoption_event_id"] is not None) == per_adoption]
        counts[scope + "_outcome_evidence"] = len(scoped)
        for outcome in ("succeeded", "failed", "inconclusive"):
            counts[scope + "_" + outcome + "_evidence"] = sum(
                item["claims"][0]["outcome"] == outcome for item in scoped)
    counts["conflicted_evidence_ids"] = sum(item["state"] == "conflicted" for item in outcomes)
    counts["effective_adoption_outcome_evidence"] = sum(item["effective_adoption"] for item in good)
    for kind in ("tool_receipt", "human_feedback"):
        counts[kind + "_evidence"] = sum(item["claims"][0]["evidence_kind"] == kind for item in good)
    # Consistent evidence bindings establish an observation's existence even
    # when its result is disputed. Corrupt evidence IDs establish no binding.
    observed = [item for item in outcomes if len(item["claims"]) == 1 and
                item["claims"][0]["independent_observation_id"] is not None]
    counts["independent_observations"] = len({item["claims"][0]["independent_observation_id"]
                                              for item in observed})
    counts["disputed_independent_observations"] = len({item["claims"][0]["independent_observation_id"]
        for item in observed if item["reason"] == "contradictory_outcomes"})
    return {"data_kind": data_kind, "window_id": window_id, "task_ids": sorted(task_ids),
            "counts": counts, "event_counts": event_counts,
            "leaves": rows(leaves, ("knowledge_id",)),
            "versions": rows(versions, ("knowledge_id", "knowledge_revision")),
            "navigation": rows(navigation, ("tree_version", "scope_revision", "node_id"), True),
            "classifications": rows(classifications, ("classification_ref", "classification_version")),
            "outcomes": outcomes}
