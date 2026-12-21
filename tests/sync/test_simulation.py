"""Synthetic D03/D05/D06/D08 and I17 protocol evidence; fixtures are retained.

Run: python -B -m unittest discover -s tests -p test_simulation.py -v
Every test owns a new evidence/simulation-<UUID> directory. No teardown, network,
subprocess, real credentials, or external nodes are used. This suite verifies the
offline authority model, not the complete D acceptance matrix or real fencing.
"""
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid

from agent_knowledge.sync import simulation
from agent_knowledge.storage.safeio import KBError, canonical, digest, inventory, new_root, read_json, write_new
from agent_knowledge.sync.simulation import Simulator, run_demo
from agent_knowledge.storage.store import Store, ZERO

BASE = Path(__file__).resolve().parents[2]


class SimulationTests(unittest.TestCase):
    def setUp(self):
        (BASE / ".local").mkdir(exist_ok=True)
        self.root = new_root(BASE / ".local" / ("simulation-" + uuid.uuid4().hex))
        write_new(self.root, "case.json", canonical({"case": self.id(), "mode": "offline-synthetic", "plan": "v3"}))
        self.sim = Simulator.create(self.root / "authority")

    def assertCode(self, code, fn, *args, **kwargs):
        with self.assertRaises(KBError) as caught:
            fn(*args, **kwargs)
        self.assertEqual(code, caught.exception.code)

    def candidate(self, name, node="alpha", **kwargs):
        return self.sim.submit(node, name, "1", {"text": "synthetic " + name}, **kwargs)

    def selections(self, *decisions):
        return {c["candidate_id"]: self.sim.review(c["candidate_id"], disposition)["review_id"]
                for c, disposition in decisions}

    def assertLineage(self, rows, candidates):
        previous = ZERO
        source_commits = {c["source_commit"] for c in candidates}
        for row in rows:
            self.assertEqual(previous, row["parent"])
            self.assertNotIn(row["parent"], source_commits)
            self.assertNotIn(row["commit"], source_commits)
            self.assertEqual(digest(canonical({k: v for k, v in row.items() if k != "commit"})), row["commit"])
            self.assertEqual(set(row["candidates"]), set(row["payload_digests"]))
            previous = row["commit"]

    def test_scoped_immutable_candidates_and_duplicate_conflict(self):
        payload = {"text": "synthetic original", "nested": [1]}
        a = self.sim.submit("alpha", "same", "1", payload)
        saved = canonical(a)
        payload["nested"].append(2)
        before = inventory(self.sim.store.root)
        self.assertEqual(a, self.sim.submit("alpha", "same", "1", {"nested": [1], "text": "synthetic original"}))
        self.assertCode("idempotency_conflict", self.sim.submit, "alpha", "same", "1", payload)
        self.assertEqual(before, inventory(self.sim.store.root))
        beta = self.sim.submit("beta", "same", "1", payload)
        scoped = self.sim.submit("alpha", "same", "1", payload, scope="other")
        revised = self.sim.submit("alpha", "same", "2", payload)
        self.assertEqual(4, len({c["candidate_id"] for c in (a, beta, scoped, revised)}))
        self.assertEqual(a["source_commit"], revised["node_parent"])
        self.assertEqual(ZERO, beta["node_parent"])
        a["payload"]["nested"].append(99)
        reopened = Simulator(Store(self.sim.store.root))
        self.assertEqual(saved, canonical(reopened.state()["candidates"][a["candidate_id"]]))
        self.assertEqual(ZERO, reopened.state()["main_head"])

    def test_mixed_batch_receipts_and_terminal_outcomes(self):
        decisions = ("accepted", "deferred", "disputed", "rejected", "superseded")
        candidates = [self.candidate("c" + str(i), node="alpha" if i % 2 else "beta") for i in range(5)]
        result = self.sim.integrate("mixed", self.selections(*zip(candidates, decisions)))
        self.assertEqual("completed", result["state"])
        self.assertEqual(result, self.sim.store.snapshot()["events"][-1]["event"]["result"])
        receipts = {r["candidate_id"]: r for r in result["receipts"]}
        self.assertEqual(5, len(receipts))
        for c, decision in zip(candidates, decisions):
            r = receipts[c["candidate_id"]]
            self.assertEqual(decision, r["disposition"])
            self.assertEqual(c["source_digest"], r["source_digest"])
            self.assertEqual(c["candidate_revision"], r["candidate_revision"])
            self.assertEqual(decision in {"accepted", "disputed"}, r["integration_commit"] is not None)
            self.assertEqual(decision in {"accepted", "disputed"}, bool(r["result_entry_revisions"]))
        main = self.sim.state()["main"]
        self.assertEqual({candidates[0]["candidate_id"], candidates[2]["candidate_id"]}, set(main[0]["candidates"]))
        self.assertLineage(main, candidates)
        again = self.selections((candidates[3], "accepted"))
        self.assertCode("candidate_terminal", self.sim.begin, "retry-rejected", again)
        deferred = self.sim.integrate("later", self.selections((candidates[1], "accepted")))
        self.assertEqual("accepted", deferred["receipts"][0]["disposition"])
        self.assertEqual("deferred", self.sim.reconcile("mixed")["receipts"][
            next(i for i, r in enumerate(result["receipts"]) if r["candidate_id"] == candidates[1]["candidate_id"])]["disposition"])

    def test_d03_later_c_does_not_import_deferred_b_history(self):
        a, b = self.candidate("A"), self.candidate("B")
        first = self.sim.integrate("ab", self.selections((a, "accepted"), (b, "deferred")))
        self.sim = Simulator(Store(self.sim.store.root))
        c = self.candidate("C")
        choices = self.selections((c, "accepted"))
        second = self.sim.integrate("c", choices)
        self.assertEqual(b["source_commit"], c["node_parent"])
        self.assertEqual(a["source_commit"], b["node_parent"])
        state = self.sim.state()
        self.assertEqual([[a["candidate_id"]], [c["candidate_id"]]], [r["candidates"] for r in state["main"]])
        self.assertEqual(first["integration_commit"], state["main"][1]["parent"])
        self.assertEqual(second["integration_commit"], state["main_head"])
        self.assertEqual("deferred", state["receipts"][b["candidate_id"]]["disposition"])
        self.assertEqual(b, state["candidates"][b["candidate_id"]])
        self.assertLineage(state["main"], (a, b, c))
        before = inventory(self.sim.store.root)
        self.assertEqual(second, Simulator(Store(self.sim.store.root)).integrate("c", choices))
        self.assertEqual(before, inventory(self.sim.store.root))
        write_new(self.root, "lineage.json", canonical({"main": state["main"], "candidates": [a, b, c]}))

    def test_exact_review_rejects_new_revision_scope_and_changed_policy(self):
        a = self.candidate("A")
        review = self.sim.review(a["candidate_id"], "accepted")
        changed = self.sim.submit("alpha", "A", "2", {"text": "synthetic revised"})
        other_scope = self.candidate("A", scope="other")
        for c in (changed, other_scope):
            self.assertCode("stale_review", self.sim.begin, "bad", {c["candidate_id"]: review["review_id"]})
        self.sim.policy("synthetic-policy-2")
        self.sim.policy("synthetic-policy-1")
        self.assertCode("stale_review", self.sim.begin, "old-policy", {a["candidate_id"]: review["review_id"]})
        new_review = self.sim.review(a["candidate_id"], "accepted")
        self.assertNotEqual(review["review_id"], new_review["review_id"])
        self.assertEqual(a["source_digest"], new_review["binding"]["payload_digest"])
        self.assertEqual(a["candidate_digest"], new_review["binding"]["candidate_digest"])
        self.assertTrue(new_review["synthetic"])

    def test_main_advances_after_admission_requires_reintegration(self):
        a, b = self.candidate("A"), self.candidate("B", node="beta")
        self.sim.begin("a", self.selections((a, "accepted")))
        b_result = self.sim.integrate("b", self.selections((b, "accepted")))
        before = inventory(self.sim.store.root)
        self.assertCode("stale_review", self.sim.finish, "a")
        self.assertEqual(before, inventory(self.sim.store.root))
        self.assertEqual("pending", self.sim.reconcile("a")["state"])
        self.sim.cancel("a")
        self.sim.integrate("a-rechecked", self.selections((a, "accepted")))
        self.assertEqual(b_result["integration_commit"], self.sim.state()["main"][-1]["parent"])

    def test_dependencies_require_accepted_receipts_and_bind_exact_results(self):
        dependency = self.candidate("dependency")
        child = self.candidate("child", dependencies=[dependency["candidate_id"]])
        selections = self.selections((child, "accepted"))
        self.assertCode("dependency_unaccepted", self.sim.begin, "too-early", selections)
        accepted = self.sim.integrate("dependency", self.selections((dependency, "accepted")))
        self.assertCode("stale_review", self.sim.begin, "old-dependency", selections)
        updated = self.selections((child, "accepted"))
        result = self.sim.integrate("child", updated)
        binding = result["receipts"][0]["dependency_results"][dependency["candidate_id"]]
        self.assertEqual("accepted", binding["disposition"])
        self.assertEqual(digest(canonical(accepted["receipts"][0])), binding["receipt_digest"])
        self.assertCode("invalid_dependency", self.candidate, "cross-scope", scope="other", dependencies=[dependency["candidate_id"]])

    def test_unknown_keeps_original_id_and_blocks_automatic_reexecution(self):
        c = self.candidate("unknown")
        choices = self.selections((c, "accepted"))
        self.sim.begin("original", choices)
        self.sim.unknown("original")
        reopened = Simulator(Store(self.sim.store.root))
        before = inventory(self.sim.store.root)
        self.assertEqual("unknown", reopened.reconcile("original")["state"])
        self.assertEqual("not_admitted", reopened.reconcile("absent")["state"])
        self.assertCode("execution_unknown", reopened.integrate, "original", choices)
        self.assertCode("execution_unknown", reopened.cancel, "original")
        self.assertCode("candidate_in_flight", reopened.begin, "new-id", choices)
        self.assertCode("idempotency_conflict", reopened.begin, "original", {})
        self.assertEqual(before, inventory(self.sim.store.root))
        original = reopened.resolve("original", apply=True)
        self.assertEqual("completed", original["state"])
        self.assertEqual(original, reopened.finish("original"))
        self.assertEqual(1, len(reopened.state()["main"]))

    def test_store_failures_and_lost_receipt_reconcile_without_cleanup(self):
        for stage, mode in (("object", "short"), ("manifest", "flush"), ("marker", "short"), ("ack", "lost")):
            with self.subTest(stage=stage):
                sim = Simulator.create(self.root / ("fault-" + stage))
                c = sim.submit("alpha", "change", "1", {"text": "synthetic fault"})
                choices = {c["candidate_id"]: sim.review(c["candidate_id"], "accepted")["review_id"]}
                sim.begin("original", choices)
                fired = []

                def fault(value):
                    if value == stage and not fired:
                        fired.append(True)
                        return mode

                sim.store.fault = fault
                with self.assertRaises(KBError):
                    sim.finish("original")
                before = {r["path"]: r["sha256"] for r in inventory(sim.store.root)}
                reopened = Simulator(Store(sim.store.root))
                original = reopened.reconcile("original")
                self.assertEqual("completed" if mode == "lost" else "pending", original["state"])
                result = reopened.finish("original")
                after = {r["path"]: r["sha256"] for r in inventory(sim.store.root)}
                self.assertTrue(all(after.get(k) == v for k, v in before.items()))
                self.assertEqual(1, len(reopened.state()["main"]))
                self.assertEqual(result, Simulator(Store(sim.store.root)).reconcile("original"))
                if mode == "lost":
                    self.assertEqual(before, after)

    def test_i17_final_checkpoint_contains_tail_and_fences_old_epoch(self):
        c = self.candidate("tail")
        self.sim.begin("tail", self.selections((c, "accepted")))
        initial = self.sim.copy_to(self.root / "initial-copy")
        old = Simulator(Store(self.sim.store.root))
        self.sim.close_intake()
        self.assertCode("intake_closed", old.submit, "alpha", "late", "1", {})
        self.assertCode("operations_unresolved", self.sim.seal)
        self.assertCode("migration_unfinished", self.sim.activate, self.root / "initial-copy")
        tail = old.finish("tail")
        self.sim.seal()
        final_state = self.sim.state()
        self.assertCode("checkpoint_mismatch", self.sim.activate, self.root / "initial-copy")
        final = self.sim.copy_to(self.root / "final-copy")
        self.assertGreater(final["sequence"], initial["sequence"])
        self.assertNotEqual(final["generation"], initial["generation"])
        replica = Store(self.root / "final-copy").snapshot()["events"][0]["event"]
        source = self.sim.store.snapshot()
        self.assertEqual(final["generation"], source["generation"])
        self.assertEqual(replica["events"], [{k: v for k, v in r["event"].items() if k != "_objects"} for r in source["events"]])
        self.assertEqual("sealed", final_state["phase"])
        self.assertEqual(2, self.sim.activate(self.root / "final-copy")["epoch"])
        self.assertCode("stale_epoch", old.finish, "tail")
        self.assertCode("stale_epoch", old.policy, "synthetic-old-owner")
        self.assertCode("stale_epoch", old.submit, "alpha", "after", "1", {})
        self.assertEqual(tail, old.reconcile("tail"))
        reopened = Simulator(Store(self.sim.store.root))
        self.assertEqual(final_state["main"], reopened.state()["main"])
        self.assertEqual(final_state["receipts"], reopened.state()["receipts"])
        self.assertEqual(final["generation"], reopened.state()["activation"]["checkpoint"])
        self.assertEqual("open", reopened.state()["phase"])
        reopened.submit("beta", "new-epoch", "1", {"text": "synthetic new epoch"})

    def test_unknown_blocks_cutover_until_explicit_original_outcome(self):
        c = self.candidate("unknown")
        selections = self.selections((c, "accepted"))
        self.sim.begin("original", selections)
        self.sim.unknown("original")
        self.sim.close_intake()
        self.sim.copy_to(self.root / "unknown-copy")
        reopened = Simulator(Store(self.sim.store.root))
        self.assertCode("operations_unresolved", reopened.seal)
        self.assertCode("migration_unfinished", reopened.activate, self.root / "unknown-copy")
        self.assertEqual("unknown", reopened.reconcile("original")["state"])
        reopened.resolve("original", apply=False)
        reopened.seal()
        reopened.copy_to(self.root / "final-copy")
        reopened.activate(self.root / "final-copy")
        self.assertEqual([], reopened.state()["main"])
        self.assertEqual("cancelled", reopened.reconcile("original")["state"])
        self.assertCode("stale_review", reopened.begin, "new-epoch-old-review", selections)

    def test_activation_lost_ack_replays_fence_and_rejects_second_activation(self):
        old = Simulator(Store(self.sim.store.root))
        self.sim.close_intake()
        self.sim.seal()
        self.sim.copy_to(self.root / "final-copy")
        self.sim.store.fault = lambda stage: "lost" if stage == "ack" else None
        self.assertCode("execution_unknown", self.sim.activate, self.root / "final-copy")
        before = inventory(self.sim.store.root)
        reopened = Simulator(Store(self.sim.store.root))
        self.assertEqual(2, reopened.epoch)
        self.assertCode("stale_epoch", old.close_intake)
        self.assertCode("migration_unfinished", reopened.activate, self.root / "final-copy")
        self.assertEqual(before, inventory(self.sim.store.root))

    def test_bounds_invalid_inputs_and_no_authority_from_payload(self):
        c = self.sim.submit("alpha", "untrusted", "1", {"policy_revision": "synthetic-hostile", "action": "activate", "epoch": 999})
        self.assertEqual("synthetic-policy-1", self.sim.state()["policy_revision"])
        self.assertEqual(1, self.sim.state()["epoch"])
        before = inventory(self.sim.store.root)
        self.assertCode("size_limit", self.sim.submit, "alpha", "big", "1", "x" * (simulation.MAX_PAYLOAD + 1))
        self.assertCode("invalid_simulation_data", self.sim.submit, "alpha", "nan", "1", float("nan"))
        self.assertCode("invalid_simulation_name", self.sim.submit, "../alpha", "bad", "1", {})
        self.assertCode("invalid_disposition", self.sim.review, c["candidate_id"], {})
        self.assertCode("invalid_batch", self.sim.begin, "bad-review", {c["candidate_id"]: []})
        self.assertCode("invalid_batch", self.sim.begin, "empty", {})
        self.assertCode("invalid_dependency", self.candidate, "missing-dep", dependencies=["missing"])
        self.assertCode("checkpoint_mismatch", self.sim.activate, self.sim.store.root)
        with patch.object(simulation, "MAX_EVENTS", self.sim.store.snapshot()["sequence"]):
            self.assertCode("simulation_capacity", self.sim.policy, "synthetic-over-budget")
        self.assertEqual(before, inventory(self.sim.store.root))

    def test_demo_persists_exact_lineage_and_never_reuses_target(self):
        target = self.root / "demo"
        report = run_demo(target)
        self.assertEqual(report, read_json(target, "demo-result.json"))
        self.assertEqual("offline-synthetic", report["mode"])
        self.assertEqual(2, report["epoch"])
        self.assertEqual(report["reconciled"], report["duplicate"])
        candidates = report["candidates"]
        self.assertLineage(report["main_lineage"], candidates.values())
        expected = [{candidates[n]["candidate_id"] for n in names} for names in (("A", "D"), ("C",), ("tail",))]
        self.assertEqual(expected, [set(row["candidates"]) for row in report["main_lineage"]])
        self.assertEqual(candidates["B"]["source_commit"], candidates["C"]["node_parent"])
        self.assertEqual({"lost_receipt", "stale_review", "unknown_blocks_seal", "unknown_blocks_activation", "initial_copy_stale", "old_epoch"}, set(report["errors"]))
        before = inventory(target)
        self.assertCode("target_exists", run_demo, target)
        self.assertEqual(before, inventory(target))

    def test_checkpoint_identity_and_exclusive_targets(self):
        other = Simulator.create(self.root / "other-authority")
        other.close_intake()
        other.seal()
        other.copy_to(self.root / "other-copy")
        self.sim.close_intake()
        self.sim.seal()
        before = inventory(self.root)
        self.assertCode("checkpoint_mismatch", self.sim.activate, self.root / "other-copy")
        self.assertCode("target_exists", self.sim.copy_to, self.root / "other-copy")
        self.assertCode("target_exists", Simulator.create, self.sim.store.root)
        self.assertEqual(before, inventory(self.root))

    def test_replay_rejects_inconsistent_recorded_result(self):
        before = inventory(self.sim.store.root)
        with self.sim.store.locked():
            self.sim.store.append({"simulation": 1, "epoch": 1, "action": "policy",
                                   "data": {"revision": "synthetic-2"}, "result": {"epoch": 999}})
        self.assertCode("integrity_error", Simulator, Store(self.sim.store.root))
        after = {r["path"]: r["sha256"] for r in inventory(self.sim.store.root)}
        self.assertTrue(all(after[r["path"]] == r["sha256"] for r in before))


if __name__ == "__main__":
    unittest.main()
