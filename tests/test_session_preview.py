"""Synthetic in-memory archive cases. No store, client or session fixtures."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from threading import Barrier
import unittest

from agent_knowledge.tasks.session_preview import ArchiveSimulator, compare_for_archive


START = "2026-01-01T00:00:00Z"
END = "2026-02-01T00:00:00Z"


def claim(key, result=True, **changes):
    return {"claim_id": key, "project_id": "p", "subject_key": "widget",
            "question_key": "ready", "conclusion": result,
            "conditions": {"equals": {"mode": "blue"}},
            "valid_time": {"start": START, "end": END},
            "source_ids": ["fixture"], "evidence_ids": ["observation"], **changes}


def update(sim, task="a", **changes):
    version = dict(source_revision=4, cutoff=8, authorization_revision=2, authorized=True)
    sim.update_task(task, **{**version, **changes})


def simulator(existing=()):
    sim = ArchiveSimulator("p", existing)
    update(sim)
    update(sim, "b")
    return sim


class ComparisonTests(unittest.TestCase):
    def test_condition_and_time(self):
        cases = [
            ("coexist", claim("y", False, conditions={"equals": {"mode": "red"}})),
            ("coexist", claim("y", False, valid_time={"start": END, "end": None})),
            ("coexist", claim("y", False, question_key="other")),
            ("coexist", claim("y", False, subject_key="other")),
            ("coexist", claim("y", conditions={"all": True})),
            ("conflict", claim("y", False, conditions={"all": True})),
            ("conflict", claim("y", False, valid_time={"start": START, "end": None})),
            ("conflict", claim("y", False, valid_time={"start": END})),
            ("conflict", claim("y", False, conditions={})),
            ("conflict", claim("y", False, supersedes=["x"], mtime=200)),
            ("conflict", claim("y", 1)),
            ("review", claim("y", supersedes=["x"])),
            ("review", claim("y", valid_time=None)),
            ("different_project", claim("y", False, project_id="other")),
        ]
        for expected, right in cases:
            with self.subTest(right=right):
                self.assertEqual(compare_for_archive(claim("x"), right), expected)
                self.assertEqual(compare_for_archive(right, claim("x")), expected)

    def test_provenance_is_a_set_and_time_is_normalized(self):
        first = claim("x", 1, source_ids=["s", "fixture"], evidence_ids=["e", "observation"])
        other = claim("y", 1.0, source_ids=["fixture", "s", "s"], recorded_at=12,
                      evidence_ids=["observation", "e"],
                      valid_time={"start": "2026-01-01T08:00:00+08:00", "end": END})
        self.assertEqual(compare_for_archive(first, other), "duplicate")
        for field in ("source_ids", "evidence_ids"):
            changed = {**other, field: ["new"]}
            sim = simulator([first])
            receipt = sim.simulate_commit(sim.preview("a", "batch", [changed]))
            self.assertEqual(receipt.decisions[0].action, "revision")
            self.assertEqual(receipt.added, ())
            self.assertEqual(sim.view("a")["usable"], ("x",))

    def test_review_only_even_without_an_existing_match(self):
        sim = simulator()
        for n, change in enumerate([dict(valid_time={}), dict(conditions=None),
                                    dict(evidence_ids=[]), dict(source_ids=[]),
                                    dict(supersedes=["unseen"]), dict(conclusion=None)]):
            plan = sim.preview("a", str(n), [claim(str(n), **change)])
            self.assertEqual(plan.decisions[0].action, "review")
            self.assertEqual(sim.simulate_commit(plan).added, ())
        with self.assertRaisesRegex(ValueError, "invalid_claim"):
            sim.preview("a", "invalid", [claim("x", valid_time={"start": "bad"})])

    def test_project_filter_precedes_comparison_and_input_is_detached(self):
        existing = [claim("x"), claim("hidden", False, project_id="q")]
        before = deepcopy(existing)
        sim = simulator(existing)
        original = sim.view("a")
        self.assertEqual(original["usable"], ("x",))
        with self.assertRaisesRegex(ValueError, "project_mismatch"):
            sim.preview("a", "batch", [claim("foreign", project_id="q")])
        candidate = claim("y", False, source_ids=["s2"], evidence_ids=["e2"])
        plan = sim.preview("a", "batch", [candidate])
        self.assertEqual(sim.view("a"), original)
        self.assertEqual(existing, before)
        self.assertNotIn("hidden", repr(plan))
        candidate["evidence_ids"].append("late")
        existing[0]["conditions"]["equals"]["mode"] = "red"
        result = sim.simulate_commit(plan)
        self.assertEqual(result.decisions[0].references,
                         (("x", ("fixture",), ("observation",)), ("y", ("s2",), ("e2",))))
        self.assertEqual(sim.view("b")["disputed"], ("x", "y"))
        self.assertEqual(sim.view("a")["usable"], ())

    def test_one_hundred_equivalent_claims(self):
        sim = simulator()
        plan = sim.preview("a", "batch", [claim(str(i), mtime=i) for i in range(100)])
        self.assertEqual([d.action for d in plan.decisions], ["add"] + ["duplicate"] * 99)
        self.assertEqual(sim.simulate_commit(plan, indexed=True).added, ("0",))
        self.assertEqual(sim.view("a")["usable"], ("0",))
        self.assertEqual(sim.preview("b", "next", [claim("more")]).decisions[0].action,
                         "duplicate")


class PlanTests(unittest.TestCase):
    def test_same_id_different_payload_stops_the_batch(self):
        sim = simulator()
        with self.assertRaisesRegex(ValueError, "claim_id_collision"):
            sim.preview("a", "bad", [claim("x"), claim("x", 1)])
        late = sim.preview("b", "late", [claim("y", question_key="other"), claim("x", False)])
        first = sim.preview("a", "batch", [claim("x"), claim("x")])
        self.assertEqual(sim.simulate_commit(first, indexed=True).added, ("x",))
        with self.assertRaisesRegex(ValueError, "claim_id_collision"):
            sim.simulate_commit(late)
        self.assertEqual(sim.view("b"), {"usable": ("x",), "disputed": (),
                                         "committed_unindexed": ()})

    def test_batch_identity_binds_task_order_revision_and_payload(self):
        sim = simulator()
        rows = [claim("x"), claim("y", question_key="other")]
        first = sim.preview("a", "batch", rows)
        others = [sim.preview("a", "batch", rows[::-1]), sim.preview("b", "batch", rows),
                  sim.preview("a", "batch", rows, candidate_revision=2),
                  sim.preview("a", "batch", [claim("z")])]
        receipt = sim.simulate_commit(first)
        for changed in others:
            with self.assertRaisesRegex(ValueError, "idempotency_conflict"):
                sim.simulate_commit(changed)
        again = sim.preview("a", "batch", rows)
        self.assertIs(sim.simulate_commit(again, indexed=True), receipt)
        self.assertEqual(sim.view("b")["committed_unindexed"], ("x", "y"))

    def test_foreign_tampered_and_outdated_plans(self):
        for change in [dict(source_revision=5), dict(cutoff=9), dict(authorization_revision=3)]:
            sim = simulator()
            plan = sim.preview("a", "batch", [claim("x")])
            with self.assertRaisesRegex(ValueError, "stale_plan"):
                simulator().simulate_commit(plan)
            with self.assertRaisesRegex(ValueError, "changed_plan"):
                sim.simulate_commit(replace(plan, payload="[]"))
            update(sim, **change)
            with self.assertRaisesRegex(ValueError, "stale_plan"):
                sim.simulate_commit(plan)
            self.assertEqual(sim.view("a")["committed_unindexed"], ())

    def test_revocation_dominates_late_grants_and_stale_progress(self):
        sim = simulator()
        old = sim.preview("a", "old", [claim("x")])
        update(sim, authorized=False, source_revision=3, cutoff=7)
        for version in (1, 2):
            with self.assertRaises(ValueError):
                update(sim, authorization_revision=version, source_revision=6, cutoff=10)
        with self.assertRaisesRegex(ValueError, "revoked_generation"):
            update(sim)
        with self.assertRaises(PermissionError):
            sim.preview("a", "revoked", [claim("x")])
        with self.assertRaises(PermissionError):
            sim.view("a")
        with self.assertRaises(PermissionError):
            sim.simulate_commit(old)
        for change in (dict(source_revision=3), dict(cutoff=7)):
            with self.assertRaisesRegex(ValueError, "stale_progress"):
                update(sim, authorization_revision=3, **change)
        update(sim, authorization_revision=3)
        with self.assertRaisesRegex(ValueError, "stale_plan"):
            sim.simulate_commit(old)
        new = sim.preview("a", "new", [claim("x")])
        for authorized in (False, True):
            with self.assertRaisesRegex(ValueError, "stale_authorization"):
                update(sim, authorized=authorized)
        update(sim, authorization_revision=3)
        self.assertEqual(sim.simulate_commit(new).added, ("x",))

    def test_late_updates_cannot_roll_back_current_progress(self):
        sim = simulator()
        update(sim, source_revision=5, cutoff=10)
        current = sim.preview("a", "batch", [claim("x")])
        for change in (dict(source_revision=4, cutoff=11), dict(source_revision=6, cutoff=9)):
            with self.assertRaisesRegex(ValueError, "stale_progress"):
                update(sim, **change)
        self.assertEqual(sim.simulate_commit(current).added, ("x",))


class ConflictTests(unittest.TestCase):
    def test_batch_quarantines_both_sides_and_keeps_unrelated_additions(self):
        sim = simulator()
        rows = [claim("x"), claim("dup"), claim("y", False), claim("ok", question_key="other")]
        plan = sim.preview("a", "one", rows)
        self.assertEqual([d.action for d in plan.decisions], ["conflict"] * 3 + ["add"])
        self.assertEqual(sim.simulate_commit(plan, indexed=True).added, ("ok",))
        self.assertEqual(sim.view("a")["disputed"], ("dup", "x", "y"))
        self.assertEqual(sim.view("a")["usable"], ("ok",))

    def test_unindexed_winner_is_rechecked_and_both_sides_stay_isolated(self):
        sim = simulator()
        first = sim.preview("a", "first", [claim("x")])
        late = sim.preview("b", "late", [claim("y", False)])
        self.assertEqual(late.decisions[0].action, "add")
        receipt = sim.simulate_commit(first)
        self.assertEqual(receipt.status, "committed_unindexed")
        self.assertEqual(sim.view("b")["committed_unindexed"], ("x",))
        repeat = sim.preview("b", "repeat", [claim("repeat")])
        self.assertEqual(sim.simulate_commit(repeat).added, ())
        self.assertEqual(sim.simulate_commit(late, indexed=True).decisions[0].action, "conflict")
        self.assertIs(sim.simulate_commit(first), receipt)
        for result in (True, False):
            plan = sim.preview("a", str(result), [claim(str(result), result)])
            self.assertEqual(plan.decisions[0].action, "conflict")
        self.assertEqual(sim.view("b")["disputed"], ("x", "y"))
        self.assertEqual(sim.view("a")["usable"], ())

    def test_reauthorized_preview_rechecks_an_intervening_commit(self):
        sim = simulator()
        stale = sim.preview("a", "stale", [claim("x")])
        update(sim, authorization_revision=3, authorized=False)
        update(sim, authorization_revision=4)
        fresh = sim.preview("a", "fresh", [claim("x")])
        other = sim.preview("b", "other", [claim("y", False)])
        sim.simulate_commit(other, indexed=True)
        self.assertEqual(sim.view("a")["usable"], ("y",))
        with self.assertRaisesRegex(ValueError, "stale_authorization"):
            update(sim, authorization_revision=3)
        with self.assertRaisesRegex(ValueError, "stale_plan"):
            sim.simulate_commit(stale)
        self.assertEqual(sim.simulate_commit(fresh, indexed=True).added, ())
        self.assertEqual(sim.view("a")["usable"], ())
        self.assertEqual(sim.view("b")["disputed"], ("x", "y"))

    def test_two_previews_race_at_commit(self):
        for opposite in (True, False):
            sim = simulator()
            plans = [sim.preview("a", "one", [claim("x")]),
                     sim.preview("b", "two", [claim("y", not opposite)])]
            self.assertEqual([p.decisions[0].action for p in plans], ["add", "add"])
            start = Barrier(2, timeout=5)

            def submit(plan):
                start.wait()
                return sim.simulate_commit(plan, indexed=True)

            with ThreadPoolExecutor(max_workers=2) as pool:
                receipts = list(pool.map(submit, plans))
            self.assertEqual(sum(len(r.added) for r in receipts), 1)
            view = sim.view("a")
            if opposite:
                self.assertEqual(view["usable"], ())
                self.assertEqual(view["disputed"], ("x", "y"))
            else:
                self.assertEqual(len(view["usable"]), 1)
                self.assertEqual(view["disputed"], ())
