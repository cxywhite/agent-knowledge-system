"""Pure in-memory stage-two fixtures; no store, network, or private documents."""
import copy
import itertools
import random
import unittest
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import event
from agent_knowledge.usage.projection import project


def uid(number):
    return str(uuid.UUID(int=number))


NODE, OWNER, MAINTAINER, OTHER = map(uid, (1, 2, 3, 4))
REV, REV2, CHECKPOINT, TREE = (letter * 64 for letter in "abcf")
POLICY = {"node_id": NODE, "owner_actor_id": OWNER,
          "maintenance_actor_ids": [MAINTAINER], "control_checkpoint": CHECKPOINT}


def make(kind, number, payload, actor=OWNER, node=NODE):
    return event(kind, uid(number), node, actor, payload)


def task(number=100, window=10, requested=True, kind="synthetic", actor=OWNER):
    return make("task", number, {"task_id": uid(number), "window_id": uid(window),
                "data_kind": kind, "retrieval_requested": requested}, actor)


def delivery(number=300, tid=100, kid=200, revision=REV, mode="direct", actor=OWNER,
             tree=TREE, scope="initial", nodes=(901, 902), classification=("d" * 64, "e" * 64)):
    nav_id = uid(10000 + number) if mode == "navigation" else None
    navigation = {"tree_version": tree, "scope_revision": scope, "nodes": list(map(uid, nodes))}
    return make("delivery", number, {"task_id": uid(tid), "knowledge_id": uid(kid),
                "knowledge_revision": revision, "mode": mode, "navigation_id": nav_id,
                "navigation": navigation if nav_id else None,
                "classification": dict(zip(("ref", "version"), classification)),
                "control_checkpoint": CHECKPOINT, "scope_revision": scope}, actor)


def adoption(number=400, receipt=None, tid=100, kid=200, revision=REV, actor=OWNER, **changes):
    payload = {"task_id": uid(tid), "knowledge_id": uid(kid), "knowledge_revision": revision,
               "delivery_receipt_id": None, "navigation_id": None}
    if receipt:
        payload.update({key: receipt["payload"][key] for key in
                        ("task_id", "knowledge_id", "knowledge_revision", "navigation_id")})
        payload["delivery_receipt_id"] = receipt["event_id"]
    payload.update(changes)
    return make("adoption", number, payload, actor)


def correction(number, target, replacement, actor=OWNER):
    return make("correction", number, {"target_event_id": target["event_id"],
                "replacement": replacement["payload"]}, actor)


def retract(number, target, actor=OWNER):
    return make("retraction", number, {"target_event_id": target["event_id"]}, actor)


def resolution(number, root, candidates, selection=None, supersedes=(), actor=MAINTAINER):
    return make("resolution", number, {"root_event_id": root["event_id"],
                "candidates": sorted(item["event_id"] for item in candidates),
                "selection": selection["event_id"] if selection else None,
                "supersedes": sorted(item["event_id"] for item in supersedes)}, actor)


def outcome(number, adoption_event=None, result="succeeded", evidence=700, tid=100,
            actor=OWNER, kind="tool_receipt", observation=800):
    source = None if adoption_event is None else adoption_event["payload"]
    if source and "replacement" in source:
        source = source["replacement"]
    return make("outcome", number, {"task_id": uid(tid),
                "adoption_event_id": adoption_event["event_id"] if adoption_event else None,
                "knowledge_id": source["knowledge_id"] if source else None,
                "knowledge_revision": source["knowledge_revision"] if source else None,
                "evidence_id": uid(evidence), "evidence_kind": kind, "outcome": result,
                "independent_observation_id": uid(observation) if observation is not None else None}, actor)


def search(number, tid=100, match="no_match", actor=OWNER):
    return make("search", number, {"task_id": uid(tid), "request_fingerprint": REV,
                "match_status": match, "coverage_status": "complete", "generation": REV,
                "index_generation": REV, "control_checkpoint": CHECKPOINT,
                "scope_revision": "initial"}, actor)


def assessment(number, tid=100, receipt=None, value="not_used", actor=OWNER, result="succeeded"):
    return make("assessment", number, {"task_id": uid(tid),
                "delivery_receipt_id": receipt["event_id"] if receipt else None,
                "assessment": value, "reason": "uncertain", "agent_outcome": result}, actor)


class UsageProjectionTests(unittest.TestCase):
    def view(self, *events):
        return project(events, POLICY)

    def partition(self, *events):
        return self.view(*events)["partitions"][0]

    def state(self, view, item):
        return view["event_states"][item["event_id"]]["state"]

    def code(self, code, function, *args):
        with self.assertRaises(KBError) as caught:
            function(*args)
        self.assertEqual(code, caught.exception.code)

    def branch(self):
        t, d1, d2 = task(), delivery(), delivery(301, kid=201)
        a = adoption(receipt=d1)
        c1 = correction(501, a, adoption(410, d1))
        c2 = correction(502, a, adoption(411, d2))
        return t, d1, d2, a, c1, c2

    def test_schema_empty_and_exact_policy(self):
        view = self.view()
        self.assertEqual("knowledge-usage-projection/2", view["schema"])
        self.assertEqual([], view["partitions"])
        self.assertEqual({}, view["event_states"])
        self.assertEqual(64, len(view["projection_revision"]))
        self.code("invalid_fields", project, [], dict(POLICY, trusted=True))
        self.code("invalid_policy", project, [], dict(POLICY, maintenance_actor_ids=MAINTAINER))
        self.code("invalid_digest", project, [], dict(POLICY, control_checkpoint="initial"))

    def test_envelope_integrity_task_identity_and_id_collision_fail_closed(self):
        t = task()
        altered = copy.deepcopy(t)
        altered["payload"]["retrieval_requested"] = False
        self.code("integrity_error", project, [altered], POLICY)
        self.code("event_id_collision", project, [t, task(requested=False)], POLICY)
        self.code("event_id_collision", project, [task(requested=False), t], POLICY)
        payload = copy.deepcopy(t["payload"])
        self.code("identity_mismatch", make, "task", 101, payload)

    def test_all_small_set_permutations_replay_and_batch_boundaries(self):
        t, d = task(), delivery(mode="navigation")
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, d))
        r = retract(600, c)
        events = [t, d, a, c, r]
        expected = self.view(*events)
        self.assertEqual(0, expected["partitions"][0]["counts"]["adopted_tasks"])
        for ordering in itertools.permutations(events):
            self.assertEqual(expected, project(iter(ordering), POLICY))
            for boundary in range(len(ordering) + 1):
                accumulated = list(ordering[:boundary])
                project(accumulated, POLICY)
                accumulated.extend(ordering[boundary:])
                accumulated.extend(ordering[:boundary])
                self.assertEqual(expected, project(accumulated, POLICY))

    def test_branch_permutations_and_identical_semantic_leaves(self):
        events = self.branch()
        expected = self.view(*events)
        for ordering in itertools.permutations(events):
            self.assertEqual(expected, self.view(*ordering))
        t, d1, _, a, c1, _ = events
        c2 = correction(502, a, adoption(412, d1))
        view = self.partition(t, d1, a, c1, c2)
        self.assertEqual(1, view["counts"]["adopted_task_knowledge_pairs"])
        self.assertEqual(2, view["counts"]["effective_adoption_events"])
        self.assertEqual(0, view["counts"]["conflicted_events"])

    def test_input_and_output_detached_and_policy_checkpoint_changes_revision(self):
        events = [task(), delivery(mode="navigation")]
        policy = copy.deepcopy(POLICY)
        before = copy.deepcopy((events, policy))
        view = project(events, policy)
        self.assertEqual(before, (events, policy))
        altered = project(events, dict(policy, control_checkpoint=REV))
        self.assertNotEqual(view["projection_revision"], altered["projection_revision"])
        self.assertEqual(view["partitions"], altered["partitions"])
        view["partitions"][0]["task_ids"].append(uid(99))
        view["event_states"][uid(100)]["state"] = "changed"
        self.assertEqual(before, (events, policy))
        self.assertEqual(1, project(events, policy)["partitions"][0]["counts"]["tasks"])

    def test_other_node_rejected_and_cannot_supply_a_reference(self):
        d = delivery()
        foreign = event("delivery", d["event_id"], uid(99), OWNER, d["payload"])
        a = adoption(receipt=d)
        view = self.view(task(), foreign, a)
        self.assertEqual("rejected", self.state(view, foreign))
        self.assertEqual("rejected", self.state(view, a))
        self.assertEqual(0, view["partitions"][0]["counts"]["delivery_receipts"])

    def test_actor_binding_and_unauthorized_feedback_excluded_from_denominator(self):
        t, d = task(), delivery()
        bad_delivery = delivery(301, actor=OTHER)
        bad_adoption = adoption(401, d, actor=OTHER)
        bad_assessment = assessment(601, receipt=d, actor=OTHER)
        view = self.view(t, d, bad_delivery, bad_adoption, bad_assessment)
        for item in (bad_delivery, bad_adoption, bad_assessment):
            self.assertEqual("rejected", self.state(view, item))
        counts = view["partitions"][0]["counts"]
        self.assertEqual(1, counts["reading_tasks"])
        self.assertEqual(0, counts["feedback_tasks"])
        self.assertEqual(1, counts["reading_no_feedback_tasks"])

    def test_missing_task_delivery_and_null_receipt_self_report(self):
        t, d = task(), delivery()
        a, unlinked = adoption(receipt=d), adoption(401)
        self.assertEqual("pending_reference", self.state(self.view(a), a))
        view = self.view(t, a, unlinked)
        self.assertEqual("pending_reference", self.state(view, a))
        self.assertEqual("unlinked", self.state(view, unlinked))
        self.assertEqual(0, view["partitions"][0]["counts"]["adopted_tasks"])
        self.assertEqual(1, view["partitions"][0]["counts"]["unlinked_events"])
        self.assertEqual("effective", self.state(self.view(t, a, unlinked, d), a))

    def test_cross_task_revision_navigation_and_wrong_reference_kind_rejected(self):
        t, other_task, d = task(), task(101), delivery(mode="navigation")
        invalid = [adoption(401, d, task_id=uid(101)),
                   adoption(402, d, knowledge_revision=REV2),
                   adoption(403, d, navigation_id=uid(999)),
                   adoption(404, d, delivery_receipt_id=t["event_id"])]
        view = self.view(t, other_task, d, *invalid)
        self.assertTrue(all(self.state(view, item) == "rejected" for item in invalid))
        self.assertEqual(0, view["partitions"][0]["counts"]["adopted_tasks"])

    def test_late_retraction_authorization_exact_target_and_independent_adoption(self):
        t, d = task(), delivery(mode="navigation")
        a, other = adoption(receipt=d), adoption(401, d)
        r = retract(600, a)
        self.assertEqual("pending_reference", self.state(self.view(r), r))
        view = self.view(r, t, d, a, other)
        self.assertEqual("retracted", self.state(view, a))
        self.assertEqual("effective", self.state(view, other))
        self.assertEqual(1, view["partitions"][0]["counts"]["adopted_tasks"])
        self.assertTrue(all(row["successful_navigation_tasks"] == 1
                            for row in view["partitions"][0]["navigation"]))
        unauthorized = retract(601, other, OTHER)
        self.assertEqual("rejected", self.state(self.view(*[r, t, d, a, other, unauthorized]), unauthorized))
        all_retracted = self.partition(r, t, d, a, other, retract(602, other, MAINTAINER))
        self.assertEqual(0, all_retracted["counts"]["adopted_tasks"])
        self.assertEqual(1, all_retracted["counts"]["delivery_receipts"])
        self.assertTrue(all(row["successful_navigation_tasks"] == 0 for row in all_retracted["navigation"]))

    def test_maintenance_correction_uses_original_actor_delivery_and_frozen_task(self):
        t, d, other = task(), delivery(), delivery(301, kid=201)
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, other), MAINTAINER)
        view = self.view(c, t, d, other, a)
        self.assertEqual("superseded", self.state(view, a))
        self.assertEqual("effective", self.state(view, c))
        leaves = view["partitions"][0]["leaves"]
        self.assertEqual([0, 1], [row["adopted_tasks"] for row in leaves])
        self.assertEqual(2, view["partitions"][0]["counts"]["delivery_receipts"])
        bad = correction(501, a, adoption(411, other), OTHER)
        cross = correction(502, a, adoption(412, other, task_id=uid(101)))
        bad_delivery = delivery(302, kid=201, actor=MAINTAINER)
        bad_actor = correction(503, a, adoption(413, bad_delivery), MAINTAINER)
        bad_view = self.view(t, task(101, window=11), d, other, a, bad, cross, bad_delivery, bad_actor)
        for item in (bad, cross, bad_actor):
            self.assertEqual("rejected", self.state(bad_view, item))
        self.assertEqual("effective", self.state(bad_view, a))

    def test_pending_correction_does_not_suppress_valid_target(self):
        t, d, future = task(), delivery(), delivery(301, kid=201)
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, future))
        view = self.view(t, d, a, c)
        self.assertEqual("effective", self.state(view, a))
        self.assertEqual("pending_reference", self.state(view, c))
        self.assertEqual("superseded", self.state(self.view(t, d, a, c, future), a))

    def test_retracted_correction_never_revives_predecessor_or_retracts_child(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, d))
        r = retract(600, c)
        view = self.view(t, d, a, c, r)
        self.assertEqual("superseded", self.state(view, a))
        self.assertEqual("retracted", self.state(view, c))
        self.assertEqual(0, view["partitions"][0]["counts"]["adopted_tasks"])
        child = correction(501, c, adoption(411, d))
        self.assertEqual("effective", self.state(self.view(t, d, a, c, r, child), child))

    def test_branch_pauses_group_but_independent_same_task_adoption_survives(self):
        t, d1, d2, a, c1, c2 = events = self.branch()
        independent = adoption(402, d1)
        view = self.view(*events, independent)
        for item in (a, c1, c2):
            self.assertEqual("conflicted", self.state(view, item))
        counts = view["partitions"][0]["counts"]
        self.assertEqual(1, counts["conflicted_adoption_groups"])
        self.assertEqual(1, counts["adopted_tasks"])
        self.assertEqual(1, counts["adopted_task_knowledge_pairs"])

    def test_resolution_exhaustive_authorized_selection_and_optional_discard(self):
        *_, a, c1, c2 = events = self.branch()
        good = resolution(600, a, [c1, c2], c2)
        view = self.view(*events, good)
        self.assertEqual("effective", self.state(view, c2))
        self.assertEqual("discarded", self.state(view, c1))
        incomplete = resolution(601, a, [c1], c1)
        unauthorized = resolution(602, a, [c1, c2], c1, actor=OWNER)
        for invalid, expected_state in ((incomplete, "conflicted"), (unauthorized, "rejected")):
            view = self.view(*events, invalid)
            self.assertEqual(expected_state, self.state(view, invalid))
            self.assertEqual(0, view["partitions"][0]["counts"]["adopted_tasks"])
        discard = resolution(603, a, [c1, c2])
        view = self.view(*events, discard)
        self.assertEqual("discarded", self.state(view, c1))
        self.assertEqual("discarded", self.state(view, c2))

    def test_concurrent_resolutions_explicit_supersession_and_late_decision(self):
        *_, a, c1, c2 = events = self.branch()
        r1 = resolution(600, a, [c1, c2], c1)
        r2 = resolution(601, a, [c1, c2], c2)
        conflict = self.view(*events, r1, r2)
        self.assertEqual("conflicted", self.state(conflict, r1))
        self.assertEqual("conflicted", self.state(conflict, c2))
        same_selection = resolution(604, a, [c1, c2], c1)
        self.assertEqual("conflicted", self.state(self.view(*events, r1, same_selection), c1))
        partial = resolution(602, a, [c1, c2], c1, [r1])
        self.assertEqual("conflicted", self.state(self.view(*events, r1, r2, partial), c1))
        final = resolution(603, a, [c1, c2], c2, [r1, r2])
        pending = self.view(*events, final)
        self.assertEqual("pending_reference", self.state(pending, final))
        expected = self.view(*events, r1, r2, final)
        self.assertEqual("effective", self.state(expected, c2))
        self.assertEqual("superseded", self.state(expected, r1))
        rng = random.Random(27)
        for _ in range(30):
            ordering = list(events) + [r1, r2, final]
            rng.shuffle(ordering)
            self.assertEqual(expected, self.view(*ordering, *ordering[:3]))

    def test_late_new_terminal_invalidates_stale_resolution_until_exhaustive(self):
        t, d1, d2, a, c1, c2 = events = self.branch()
        r1 = resolution(600, a, [c1, c2], c1)
        c3 = correction(503, a, adoption(414, d1))
        stale = self.view(*events, r1, c3)
        self.assertEqual("conflicted", self.state(stale, r1))
        self.assertEqual("possible_stale_resolution", stale["event_states"][r1["event_id"]]["reason"])
        self.assertEqual("conflicted", self.state(stale, c3))
        r2 = resolution(601, a, [c1, c2, c3], c3, [r1])
        fresh = self.view(r2, c3, *events, r1)
        self.assertEqual("effective", self.state(fresh, c3))
        self.assertEqual("discarded", self.state(fresh, c2))
        self.assertEqual(1, fresh["partitions"][0]["counts"]["adopted_tasks"])

    def test_resolution_exclusions_survive_retraction_of_selected_or_discarded_branch(self):
        *_, a, c1, c2 = events = self.branch()
        for selection in (None, c1, c2):
            decision = resolution(600, a, [c1, c2], selection)
            retraction = retract(601, c1)
            final_events = [*events, decision, retraction]
            expected = self.view(*final_events)
            self.assertEqual("accepted", self.state(expected, decision))
            self.assertEqual("retracted", self.state(expected, c1))
            self.assertEqual("effective" if selection is c2 else "discarded",
                             self.state(expected, c2))
            self.assertEqual(int(selection is c2),
                             expected["partitions"][0]["counts"]["adopted_tasks"])
            # Exercise every relative order of the late retraction, decision,
            # and target. The other branch and original root remain fixed.
            for tail in itertools.permutations((c1, decision, retraction)):
                self.assertEqual(expected, self.view(*events[:4], c2, *tail, *tail))
        fresh = resolution(602, a, [c1, c2], c2, [decision])
        self.assertEqual("effective", self.state(self.view(*final_events, fresh), c2))

    def test_changed_frontier_needs_fresh_resolution_even_when_semantically_identical(self):
        t, d1, d2, a, c1, c2 = events = self.branch()
        decision = resolution(600, a, [c1, c2], c1)
        replacement = correction(503, c1, adoption(414, d2))
        pending = self.view(*events, decision, replacement, retract(605, c1))
        self.assertEqual("conflicted", self.state(pending, decision))
        self.assertEqual("conflicted", self.state(pending, c2))
        self.assertEqual(0, pending["partitions"][0]["counts"]["adopted_tasks"])
        fresh = resolution(601, a, [c2, replacement], replacement, [decision])
        final = self.view(*events, decision, replacement, fresh)
        self.assertEqual("effective", self.state(final, replacement))
        self.assertEqual("discarded", self.state(final, c2))

    def test_impossible_or_missing_resolution_candidates_cannot_control_adoption(self):
        t, d = task(), delivery()
        a, other_root = adoption(receipt=d), adoption(401, d)
        cases = [([], "rejected", "empty_candidates"),
                 ([other_root], "rejected", "candidate_root_mismatch"),
                 ([d], "rejected", "invalid_candidate"),
                 ([{"event_id": uid(999)}], "pending_reference", "missing_candidate")]
        for candidates, expected_state, expected_reason in cases:
            invalid = resolution(600, a, candidates)
            view = self.view(t, d, a, other_root, invalid)
            self.assertEqual(expected_state, self.state(view, invalid))
            self.assertEqual(expected_reason, view["event_states"][invalid["event_id"]]["reason"])
            self.assertEqual("effective", self.state(view, a))
            self.assertEqual("effective", self.state(view, other_root))
            self.assertEqual(1, view["partitions"][0]["counts"]["adopted_task_knowledge_pairs"])
            self.assertEqual(0, view["partitions"][0]["counts"]["conflicted_adoption_groups"])
            self.assertEqual(view, self.view(invalid, other_root, a, d, t, invalid))

    def test_ancestor_descendant_candidates_cannot_control_terminal_correction(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        c1 = correction(500, a, adoption(410, d))
        c2 = correction(501, c1, adoption(411, d))
        for candidates in ([a, c1], [a, c2], [c1, c2]):
            invalid = resolution(600, a, candidates)
            view = self.view(t, d, a, c1, c2, invalid)
            self.assertEqual("rejected", self.state(view, invalid))
            self.assertEqual("candidate_ancestor_conflict",
                             view["event_states"][invalid["event_id"]]["reason"])
            self.assertEqual("effective", self.state(view, c2))
            self.assertEqual(1, view["partitions"][0]["counts"]["adopted_task_knowledge_pairs"])

    def test_unknown_candidate_remains_pending_until_exact_correction_arrives(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, d))
        decision = resolution(600, a, [c])
        pending = self.view(t, d, a, decision)
        self.assertEqual("pending_reference", self.state(pending, decision))
        self.assertEqual("effective", self.state(pending, a))
        complete = self.view(t, d, a, decision, c)
        self.assertEqual("accepted", self.state(complete, decision))
        self.assertEqual("discarded", self.state(complete, c))

    def test_older_root_only_decision_is_possible_stale_after_correction(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        c = correction(500, a, adoption(410, d))
        for selection in (None, a):
            decision = resolution(600, a, [a], selection)
            before = self.view(t, d, a, decision)
            self.assertEqual("accepted", self.state(before, decision))
            expected = self.view(t, d, a, c, decision)
            self.assertEqual("conflicted", self.state(expected, decision))
            self.assertEqual("possible_stale_resolution",
                             expected["event_states"][decision["event_id"]]["reason"])
            self.assertEqual("conflicted", self.state(expected, c))
            self.assertEqual(0, expected["partitions"][0]["counts"]["adopted_tasks"])
            for order in itertools.permutations((t, d, a, c, decision)):
                self.assertEqual(expected, self.view(*order, decision))
            fresh = resolution(601, a, [c], c, [decision])
            final = self.view(t, d, a, c, decision, fresh)
            self.assertEqual("superseded", self.state(final, decision))
            self.assertEqual("effective", self.state(final, c))

    def test_current_frontier_decision_cannot_hide_unsuperseded_stale_head(self):
        t, d1, d2, a, c1, c2 = events = self.branch()
        r1 = resolution(600, a, [c1, c2], c1)
        c3 = correction(503, c1, adoption(414, d1))
        r2 = resolution(601, a, [c2, c3], c3)
        conflicted = self.view(*events, r1, c3, r2)
        for item in (r1, r2, c2, c3):
            self.assertEqual("conflicted", self.state(conflicted, item))
        self.assertEqual(0, conflicted["partitions"][0]["counts"]["adopted_tasks"])
        partial = resolution(602, a, [c2, c3], c3, [r2])
        self.assertEqual("conflicted", self.state(self.view(*events, r1, c3, r2, partial), c3))
        r3 = resolution(603, a, [c2, c3], c3, [r1, r2])
        expected = self.view(*events, r1, c3, r2, r3)
        self.assertEqual("effective", self.state(expected, c3))
        self.assertEqual("discarded", self.state(expected, c2))
        for item in (r1, r2):
            self.assertEqual("superseded", self.state(expected, item))
        for tail in itertools.permutations((r1, c3, r2, r3)):
            self.assertEqual(expected, self.view(*events, *tail, r1, r3))

    def test_missing_and_cyclic_references_terminate_without_winners(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        c1 = correction(500, {"event_id": uid(501)}, adoption(410, d))
        c2 = correction(501, c1, adoption(411, d))
        r1 = resolution(600, a, [a], a, [{"event_id": uid(601)}])
        r2 = resolution(601, a, [a], a, [r1])
        view = self.view(t, d, a, c1, c2, r1, r2)
        self.assertTrue(all(self.state(view, item) == "pending_reference" for item in (c1, c2, r1, r2)))
        self.assertEqual("effective", self.state(view, a))
        self.assertEqual(view, self.view(r2, r1, c2, c1, a, d, t))

    def test_long_correction_chain_is_iterative(self):
        t, d = task(), delivery()
        root = adoption(receipt=d)
        events, previous = [t, d, root], root
        for number in range(2000, 3100):
            previous = correction(number, previous, adoption(410, d))
            events.append(previous)
        view = self.view(*reversed(events))
        self.assertEqual("effective", self.state(view, previous))
        self.assertEqual(1, view["partitions"][0]["counts"]["adopted_tasks"])

    def test_navigation_direct_cache_unknown_and_exact_classification(self):
        t = task()
        nav = delivery(mode="navigation")
        cache = delivery(301, mode="cache")
        direct = delivery(302, mode="direct")
        unknown = delivery(303, mode="unknown")
        adopted = [adoption(400 + i, receipt) for i, receipt in enumerate((cache, direct, unknown))]
        view = self.partition(t, nav, cache, direct, unknown, *adopted)
        self.assertEqual(1, view["counts"]["adopted_task_knowledge_pairs"])
        self.assertEqual(4, view["counts"]["delivery_receipts"])
        self.assertTrue(all(row["successful_navigation_tasks"] == 0 for row in view["navigation"]))
        self.assertEqual(1, len(view["classifications"]))
        self.assertEqual("d" * 64, view["classifications"][0]["classification_ref"])
        self.assertEqual(1, view["classifications"][0]["adopted_tasks"])
        linked = adoption(410, nav)
        next_view = self.partition(t, nav, cache, direct, unknown, *adopted, linked, adoption(411, nav))
        self.assertTrue(all(row["successful_navigation_tasks"] == 1 for row in next_view["navigation"]))

    def test_navigation_tree_scope_versions_and_leaf_version_rows_are_separate(self):
        t = task()
        receipts = [delivery(mode="navigation"), delivery(301, revision=REV2, mode="navigation"),
                    delivery(302, mode="navigation", tree=REV),
                    delivery(303, mode="navigation", scope=REV),
                    delivery(304, kid=201, classification=("d" * 64, REV))]
        adopted = [adoption(400 + i, receipt) for i, receipt in enumerate(receipts)]
        partition = self.partition(t, *receipts, *adopted)
        self.assertEqual(2, partition["counts"]["adopted_task_knowledge_pairs"])
        self.assertEqual(1, partition["leaves"][0]["adopted_tasks"])
        self.assertEqual(3, sum(row["adopted_tasks"] for row in partition["versions"]))
        self.assertEqual(6, len(partition["navigation"]))
        self.assertTrue(all(row["successful_navigation_tasks"] == 1 for row in partition["navigation"]))
        self.assertEqual(2, len(partition["classifications"]))

    def test_no_feedback_not_used_unknown_not_requested_no_match_denominators(self):
        tasks = [task(100), task(101), task(102), task(103, requested=False), task(104)]
        receipts = [delivery(300 + i, tid=100 + i) for i in range(3)]
        feedback = [assessment(600, receipt=receipts[0]),
                    assessment(601, tid=101, receipt=receipts[1], value="unknown")]
        counts = self.partition(*tasks, *receipts, *feedback, search(700, tid=104))["counts"]
        for name, expected in {"tasks": 5, "reading_tasks": 3, "feedback_tasks": 2,
                "no_feedback_tasks": 3, "reading_no_feedback_tasks": 1, "not_used_tasks": 1,
                "unknown_tasks": 1, "not_requested_tasks": 1, "no_match_tasks": 1,
                "task_succeeded_evidence": 0, "adoption_succeeded_evidence": 0}.items():
            self.assertEqual(expected, counts[name], name)
        invalid_delivery, invalid_search = delivery(310, tid=103), search(701, tid=103)
        view = self.view(*tasks, invalid_delivery, invalid_search)
        self.assertEqual("rejected", self.state(view, invalid_delivery))
        self.assertEqual("rejected", self.state(view, invalid_search))

    def test_outcome_layers_dedup_failure_does_not_retract_adoption(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        failed = outcome(600, a, "failed")
        replay = outcome(601, a, "failed")
        task_success = outcome(602, evidence=701)
        human = outcome(603, a, "failed", evidence=702, kind="human_feedback", observation=None)
        view = self.view(t, d, a, failed, replay, task_success, human)
        counts = view["partitions"][0]["counts"]
        self.assertEqual("effective", self.state(view, a))
        self.assertEqual(1, counts["task_succeeded_evidence"])
        self.assertEqual(2, counts["adoption_failed_evidence"])
        self.assertEqual(2, counts["tool_receipt_evidence"])
        self.assertEqual(1, counts["human_feedback_evidence"])
        self.assertEqual(1, counts["independent_observations"])
        revoked = self.partition(t, d, a, failed, replay, task_success, human, retract(900, a))
        self.assertEqual(2, revoked["counts"]["adoption_failed_evidence"])
        self.assertEqual(0, revoked["counts"]["effective_adoption_outcome_evidence"])
        self.assertEqual(1, revoked["counts"]["delivery_receipts"])

    def test_succeeded_failed_same_observation_and_target_is_conflicted(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        success, failed = outcome(600, a), outcome(601, a, "failed", evidence=701, observation=800)
        task_success = outcome(602, evidence=702)
        view = self.view(t, d, a, success, failed, task_success)
        self.assertEqual("conflicted", self.state(view, success))
        self.assertEqual("conflicted", self.state(view, failed))
        self.assertEqual("accepted", self.state(view, task_success))
        counts = view["partitions"][0]["counts"]
        self.assertEqual(2, counts["conflicted_evidence_ids"])
        self.assertEqual(0, counts["adoption_outcome_evidence"])
        self.assertEqual(1, counts["task_outcome_evidence"])
        self.assertEqual(1, counts["adopted_tasks"])
        task_failure = outcome(603, result="failed", evidence=703)
        self.assertEqual("conflicted", self.state(self.view(t, task_success, task_failure), task_success))

    def test_different_independent_observations_retain_mixed_results(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        succeeded = outcome(600, a, evidence=700, observation=800)
        failed = outcome(601, a, "failed", evidence=701, observation=801)
        duplicate = outcome(602, a, "failed", evidence=701, observation=801)
        view = self.view(t, d, a, succeeded, failed, duplicate)
        for item in (succeeded, failed, duplicate):
            self.assertEqual("accepted", self.state(view, item))
        counts = view["partitions"][0]["counts"]
        self.assertEqual(1, counts["adoption_succeeded_evidence"])
        self.assertEqual(1, counts["adoption_failed_evidence"])
        self.assertEqual(2, counts["independent_observations"])
        self.assertEqual(0, counts["conflicted_evidence_ids"])
        self.assertEqual(1, counts["adopted_tasks"])
        self.assertEqual(view, self.view(duplicate, failed, succeeded, a, d, t))
        task_success = outcome(603, evidence=702, observation=802)
        task_failure = outcome(604, result="failed", evidence=703, observation=803)
        task_view = self.partition(t, task_success, task_failure)
        self.assertEqual(1, task_view["counts"]["task_succeeded_evidence"])
        self.assertEqual(1, task_view["counts"]["task_failed_evidence"])

    def test_disputed_result_preserves_observation_existence_without_definite_outcome(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        for target, scope in ((None, "task"), (a, "adoption")):
            success = outcome(600, target, evidence=700, observation=800)
            failure = outcome(601, target, "failed", evidence=701, observation=800)
            replay = outcome(602, target, "failed", evidence=701, observation=800)
            view = self.view(t, d, a, success, failure, replay)
            partition = view["partitions"][0]
            counts = partition["counts"]
            self.assertEqual(1, counts["independent_observations"])
            self.assertEqual(1, counts["disputed_independent_observations"])
            self.assertEqual(0, counts[scope + "_succeeded_evidence"])
            self.assertEqual(0, counts[scope + "_failed_evidence"])
            self.assertEqual(2, counts["conflicted_evidence_ids"])
            self.assertTrue(all(row["reason"] == "contradictory_outcomes"
                                for row in partition["outcomes"]))
            self.assertEqual(view, self.view(replay, failure, success, a, d, t, success))

    def test_corrupt_evidence_binding_does_not_establish_an_observation(self):
        t = task()
        success = outcome(600, evidence=700, observation=800)
        corrupt = outcome(601, result="failed", evidence=700, observation=801)
        view = self.partition(t, success, corrupt)
        self.assertEqual(0, view["counts"]["independent_observations"])
        self.assertEqual(0, view["counts"]["disputed_independent_observations"])
        self.assertEqual("evidence_id_mismatch", view["outcomes"][0]["reason"])
        legitimate = outcome(602, evidence=702, observation=800)
        dispute = outcome(603, result="failed", evidence=703, observation=800)
        combined = self.partition(t, success, corrupt, legitimate, dispute)
        self.assertEqual(1, combined["counts"]["independent_observations"])
        self.assertEqual(1, combined["counts"]["disputed_independent_observations"])
        self.assertEqual(0, combined["counts"]["task_outcome_evidence"])

    def test_no_observation_id_uses_distinct_task_and_adoption_aggregate_groups(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        succeeded = outcome(600, a, evidence=700, observation=None)
        failed = outcome(601, a, "failed", evidence=701, observation=None)
        task_success = outcome(602, evidence=702, observation=None)
        distinct_experiment = outcome(603, a, evidence=703, observation=801)
        view = self.view(t, d, a, succeeded, failed, task_success, distinct_experiment)
        self.assertEqual("conflicted", self.state(view, succeeded))
        self.assertEqual("conflicted", self.state(view, failed))
        self.assertEqual("accepted", self.state(view, task_success))
        self.assertEqual("accepted", self.state(view, distinct_experiment))

    def test_reused_evidence_id_different_binding_is_conflicted(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        per_adoption, task_result = outcome(600, a), outcome(601)
        view = self.view(t, d, a, per_adoption, task_result)
        for item in (per_adoption, task_result):
            self.assertEqual("conflicted", self.state(view, item))
        rows = view["partitions"][0]["outcomes"]
        self.assertEqual(1, len(rows))
        self.assertEqual(2, len(rows[0]["claims"]))
        self.assertEqual(0, view["partitions"][0]["counts"]["task_outcome_evidence"])

    def test_outcome_pending_and_mismatched_reference_rejected(self):
        t, d = task(), delivery()
        a = adoption(receipt=d)
        result = outcome(600, a)
        self.assertEqual("pending_reference", self.state(self.view(t, result), result))
        changed = copy.deepcopy(result["payload"])
        changed["knowledge_revision"] = REV2
        invalid = make("outcome", 601, changed)
        impostor = outcome(602, a, actor=OTHER)
        view = self.view(t, d, a, result, invalid, impostor)
        self.assertEqual("rejected", self.state(view, invalid))
        self.assertEqual("rejected", self.state(view, impostor))
        self.assertEqual("accepted", self.state(view, result))

    def test_two_windows_and_data_kinds_frozen_under_late_correction(self):
        t1, t2 = task(), task(101, window=11, kind="real_observation")
        d1, d2, new = delivery(), delivery(301, tid=101), delivery(302, kid=201)
        a1, a2 = adoption(receipt=d1), adoption(401, d2)
        c = correction(500, a1, adoption(410, new))
        r = retract(600, c)
        earlier = self.view(t1, t2, d1, d2, new, a1, a2)
        frozen = copy.deepcopy(earlier)
        later = self.view(r, c, t1, t2, d1, d2, new, a1, a2)
        by_window = {row["window_id"]: row for row in later["partitions"]}
        self.assertEqual(0, by_window[uid(10)]["counts"]["adopted_tasks"])
        self.assertEqual(1, by_window[uid(11)]["counts"]["adopted_tasks"])
        self.assertEqual("synthetic", by_window[uid(10)]["data_kind"])
        self.assertEqual("real_observation", by_window[uid(11)]["data_kind"])
        self.assertEqual(frozen, earlier)
        self.assertNotEqual(earlier["projection_revision"], later["projection_revision"])
        self.assertEqual(by_window[uid(11)], earlier["partitions"][0])


if __name__ == "__main__":
    unittest.main()
