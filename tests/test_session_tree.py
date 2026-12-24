"""Synthetic event coverage, adoption, isolation and safe-stop tests."""
from dataclasses import replace
import unittest

from agent_knowledge.search.support import assess_support
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.tasks.session_preview import ArchiveSimulator
from agent_knowledge.tasks.session_tree import Binding, Frame, Host, Note, Session, SessionTree
from tests.fixtures import block_io


ROOT = Binding(1, 2, 3, 4, 5, 6, 7, 1, 1, "codex")
GROUPS = (Note("group-a", 100), Note("group-b", 100), Note("overlap", 20))
TOTAL = Note("total", 180, 11, (("group-a", 1), ("group-b", 1), ("overlap", 1)))


def view(**changes):
    return replace(Host(ROOT, 2, 2, True, (), (), ((11, "total", 180),)), **changes)


def values(tree):
    return {n["key"]: n["value"] for n in tree.recover()["leaves"]}


class SessionTests(unittest.TestCase):
    def setUp(self):
        block_io(self)
        self.host = view()
        self.tree = SessionTree(ROOT, lambda: self.host, synthetic=True)

    def seed(self):
        self.assertEqual(self.tree.ingest(Frame(1, GROUPS, True)), "recorded")
        self.assertEqual(self.tree.ingest(Frame(2, (TOTAL,), True)), "recorded")
        self.assertEqual(values(self.tree)["total"], 180)
        return self.tree.checkpoint()

    def test_explicit_opt_in_and_data_minimization(self):
        with self.assertRaises(KBError):
            SessionTree(ROOT, lambda: self.host)
        self.assertEqual(self.tree.ingest(Frame(1, (Note("raw-text", "sentinel"),))),
                         "coverage_unknown")
        self.assertEqual(self.tree.inspect()["cursor"], 0)
        self.assertNotIn("sentinel", repr(vars(self.tree)))
        self.assertNotIn("leaves", self.tree.recover())

    def test_latest_input_missing_then_offline_correction(self):
        self.seed()
        self.host = view(latest=12, applied=12)
        for i in range(3, 13):
            self.tree.ingest(Frame(i, end_turn=True))
        old = self.tree.checkpoint()
        self.assertEqual(self.tree.review(old), "covered")
        self.host = view(latest=13, applied=12)
        self.assertEqual(self.tree.review(old, action="network"), "gap")
        self.assertEqual(self.tree.inspect()["directory"], ())
        self.tree.ingest(Frame(13, (Note("offline", 1),)))
        self.assertIn("offline", self.tree.recover()["restrictions"])
        self.assertEqual(self.tree.review(old), "not_applied")
        self.host = replace(self.host, applied=13)
        self.assertEqual(self.tree.review(old), "stale")
        stamp = self.tree.checkpoint()
        self.assertEqual(self.tree.review(stamp, action="network"), "restricted")
        self.assertEqual(self.tree.review(stamp, action="publish"), "restricted")
        self.assertEqual(self.tree.review(stamp), "covered")

    def test_empty_frame_and_out_of_order(self):
        self.assertEqual(self.tree.ingest(Frame(2, (Note("no-publish", 1),))), "gap")
        self.assertEqual(self.tree.inspect()["cursor"], 0)
        self.tree.ingest(Frame(1))
        self.assertEqual(self.tree.inspect()["cursor"], 2)
        self.assertEqual(self.tree.review(self.tree.checkpoint(), action="publish"), "restricted")
        self.assertEqual(self.tree.ingest(Frame(1)), "duplicate")
        self.assertEqual(self.tree.ingest(Frame(1, GROUPS)), "collision")
        self.assertNotIn("leaves", self.tree.recover())

    def test_delayed_condition_changes_invalidate_total_and_parent(self):
        self.seed()
        self.host = view(latest=4, applied=4)
        self.tree.ingest(Frame(3, (Note("adjust-layout", 1, depends=(("total", 2),)),), True))
        self.tree.ingest(Frame(4, end_turn=True))
        self.assertTrue(self.tree.inspect()["indexed"])
        old = self.tree.checkpoint()
        self.assertEqual(self.tree.read("total", 2)["value"], 180)
        self.host = view(latest=5, applied=5)
        self.tree.ingest(Frame(5, (Note("overlap", 25, replaces=1),)))
        self.assertFalse(self.tree.inspect()["indexed"])
        self.assertNotIn("adjust-layout", values(self.tree))
        self.assertNotIn("total", values(self.tree))
        with self.assertRaises(KBError):
            self.tree.read("total", 2)
        with self.assertRaises(KBError):
            self.tree.candidates(old, completed=True)
        self.host = view(latest=6, applied=6, verified=((11, "total", 180), (12, "total", 175)))
        corrected = Note("total", 175, 12, (("group-a", 1), ("group-b", 1), ("overlap", 5)))
        self.tree.ingest(Frame(6, (corrected,), True))
        self.assertEqual(values(self.tree)["total"], 175)

    def test_conflict_and_missing_receipt_stop_before_progress(self):
        for note, reason in ((Note("overlap", 25), "review_required"),
                             (replace(TOTAL, evidence=22), "missing_receipt"),
                             (replace(TOTAL, value=200, evidence=16), "review_required")):
            self.host = view(verified=((16, "total", 200),))
            tree = SessionTree(ROOT, lambda: self.host, synthetic=True)
            tree.ingest(Frame(1, GROUPS))
            self.assertEqual(tree.ingest(Frame(2, (note,))), reason)
            self.assertEqual(tree.inspect()["cursor"], 1)
            self.assertNotIn("leaves", tree.recover())

    def test_lost_control_operation_and_receipt(self):
        old = self.seed()
        for missing in ("applied", "latest", "pending", "restrictions"):
            self.host = view(**{missing: None})
            self.assertNotEqual(self.tree.review(old), "covered")
        self.host = view(pending=(56,))
        self.assertEqual(self.tree.recover()["pending"], (56,))
        self.assertEqual(self.tree.review(old), "reconcile_only")
        with self.assertRaises(KBError):
            self.tree.candidates(old, completed=True)
        self.host = view(verified=())
        with self.assertRaisesRegex(KBError, "receipt_drift"):
            self.tree.recover()

    def test_revocation_and_foreign_binding_hide_directory_counts_and_late_results(self):
        stamp = self.seed()
        for field in vars(ROOT):
            v = getattr(ROOT, field)
            other = replace(ROOT, **{field: v + 1 if type(v) is int else "dsh"})
            self.host = view(binding=other)
            for op in (self.tree.inspect, self.tree.recover, self.tree.checkpoint,
                       lambda: self.tree.read("total", 2), lambda: self.tree.ingest(Frame(2)),
                       lambda: self.tree.candidates(stamp, completed=True)):
                with self.assertRaisesRegex(KBError, "unavailable"):
                    op()
        self.host = view(active=False)
        with self.assertRaises(KBError):
            self.tree.review(stamp)

    def test_empty_child_tree_and_separate_tasks(self):
        hosts = {6: view(), 7: view(binding=replace(ROOT, task=7), latest=1, applied=1)}
        session = Session(ROOT, hosts.get, synthetic=True)
        first = session.task(6)
        first.ingest(Frame(1, GROUPS))
        first.ingest(Frame(2, (TOTAL,)))
        self.assertIs(session.task(), first)
        first.pause()
        second = session.task(7)
        second.ingest(Frame(1, (Note("compare", 1),), True))
        self.assertEqual(values(second), {"compare": 1})
        self.assertEqual(first.recover()["state"], "paused")
        with self.assertRaisesRegex(KBError, "clarify_task"):
            session.task()
        first.resume()
        self.assertEqual(values(first)["total"], 180)
        child = replace(ROOT, branch=9)
        isolated = SessionTree(child, lambda: view(binding=child), synthetic=True)
        self.assertEqual(isolated.inspect()["revision"], 0)
        hosts[6] = view(restrictions=("offline",))
        self.assertEqual(first.review(first.checkpoint(), action="network"), "restricted")

    def test_size_and_quota_never_truncate_controls(self):
        self.seed()
        self.assertLessEqual(len(canonical(self.tree.recover())), 2048)
        self.assertEqual(self.tree.recover(budget=256)["state"], "read_directory_first")
        self.host = view(pending=tuple(range(1000000, 1000064)))
        self.assertEqual(self.tree.recover(budget=256)["state"], "read_controls_first")
        tree = SessionTree(ROOT, lambda: self.host, synthetic=True, capacity=1)
        tree.ingest(Frame(1, GROUPS))
        self.assertEqual(tree.ingest(Frame(2)), "quota")
        self.assertEqual(tree.inspect()["cursor"], 1)

    def test_duplicate_frames_do_not_grow_active_tree_or_refresh_index(self):
        self.host = view(latest=100, applied=100)
        for i in range(1, 101):
            self.tree.ingest(Frame(i, (Note("compare", 1),), True))
        v = self.tree.inspect()
        self.assertEqual((v["revision"], v["runs"]), (1, 1))
        self.assertEqual(v["directory"], (("goal", (("compare", 1),)),))
        self.assertEqual(self.tree.checkpoint(), self.tree.checkpoint())

    def test_recovery_support_and_preview_are_separate(self):
        mark = self.seed()
        self.assertEqual(self.tree.review(mark), "covered")
        rows = [dict(subject="survey", fact=n["key"], value=str(n["value"]),
                     kind="direct", conditions={"unit": "people"}, source_id="fixture",
                     evidence_id=str(n["evidence"])) for n in self.tree.recover()["leaves"]
                if n["source"] == "receipt"]
        result = assess_support({"count": {"total": "180"}, "published": {"public": "yes"}},
                                rows, subject="survey", conditions={"unit": "people"},
                                index_complete=True)
        self.assertEqual((result["state"], result["supported"]), ("related", ["count"]))
        with self.assertRaises(KBError):
            self.tree.candidates(mark)
        claims = self.tree.candidates(mark, completed=True)
        self.assertNotIn("180", repr(claims))
        owner = ArchiveSimulator("synthetic")
        owner.update_task("count", source_revision=4, cutoff=2,
                          authorization_revision=1, authorized=True)
        plan = owner.preview("count", "lesson", claims)
        self.assertEqual(plan.decisions[0].action, "add")
        self.assertEqual(owner.view("count")["usable"], ())
        self.assertEqual(owner.simulate_commit(plan, indexed=True).added, ("sample-union-rule",))
        self.assertEqual(owner.preview("count", "other", claims).decisions[0].action, "duplicate")
