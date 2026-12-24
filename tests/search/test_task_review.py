"""Protocol invariants only. Never read a store, invoke a model or score a benchmark."""
from dataclasses import replace
import unittest

from agent_knowledge.search.decision import Evidence
from agent_knowledge.search.task_review import Scope, Entry, review_task
from agent_knowledge.search.transfer import discover, Pattern
from agent_knowledge.storage.safeio import canonical, digest


class TaskReview(unittest.TestCase):
    def setUp(self):
        self.scope = Scope("reader", "project", "branch", "comparison", "grant", "snapshot")
        self.current = self.scope
        self.entries = []
        self.rows = {}
        self.reads = []
        self.add("a", "rate", "1")
        self.add("b", "rate", "1")
        self.add("c", "time", "2")

    def add(self, name, key, value, source="doc", study="one", scope="test", kind="direct"):
        ref = (name, "r")
        item = Evidence(source, ref[1], name, name + " private text")
        stamp = digest(canonical(vars(item)))
        row = dict(source_id=source, evidence_id=name, excerpt_stamp=stamp,
                   kind=kind, subject="obj", conditions={"scope": scope}, fact=key, value=value)
        self.rows[ref] = (item, [row])
        self.entries.append(Entry(ref, source, study, stamp, (key,)))

    def load(self, ref):
        self.reads.append(ref)
        return self.rows[ref]

    def check(self, **kw):
        base = dict(scope=self.scope, current=lambda: self.current, entries=self.entries,
                    load=self.load, subject="obj", conditions={"scope": "test"},
                    requirements={"rate": {"rate": "1"}, "both": {"rate": "1", "time": "2"}},
                    index_complete=True)
        return review_task(**dict(base, **kw))

    def test_supplement_and_brief(self):
        result = self.check()
        self.assertEqual(self.reads, [("a", "r"), ("c", "r")])
        self.assertEqual(result["first"]["actions"], {"rate": "supported", "both": "need_evidence"})
        self.assertEqual(result["stop"], "complete")
        self.assertEqual(result["details"]["both"]["complete_studies"], ["one"])
        self.assertNotIn("private text", str(result))
        self.assertEqual(self.check(budget=1)["stop"], "budget")
        self.assertEqual(self.check(entries=[])["stop"], "no_candidate")

    def test_evidence_over_rules_and_score(self):
        self.add("x", "time", "2", kind="method")
        out = self.check(entries=[self.entries[0], self.entries[-1]], mode="useful",
                         scores={("x", "r"): (1, 1)})
        self.assertEqual(out["details"]["both"]["missing"]["time"], "needs_direct_evidence")
        self.assertEqual(out["details"]["both"]["leads"]["time"][0]["revision"], "r")
        self.assertEqual(out["brief"]["actions"]["rate"], "supported")

    def test_opposing_reading_stays_visible(self):
        for scope, reason in [("test", "conflict"), (None, "unresolved_counterexample")]:
            entry = self.entries[2]
            extra = dict(self.rows[entry.ref][1][0], fact="rate", value="3",
                         conditions={"scope": scope} if scope else {})
            self.rows[entry.ref][1][:] = self.rows[entry.ref][1][:1] + [extra]
            out = self.check()
            self.assertEqual(out["stop"], "review_required")
            self.assertIn(("rate", "rate", reason), out["brief"]["risks"])
            self.assertEqual(out["details"]["both"]["facts"]["time"]["2"][0], ("doc", "r", "c"))
            if not scope:
                self.assertEqual(out["details"]["rate"]["leads"]["rate"][0]["evidence_id"], "c")

    def test_replication_checks_study_not_page(self):
        self.add("x", "rate", "1", "other")
        args = dict(minimum_studies=2, requirements={"measure": {"rate": "1"}})
        single = self.check(**args)
        self.assertEqual(single["stop"], "no_target")
        self.assertIsNone(single["brief"]["fact"])
        self.assertTrue(single["details"]["measure"]["facts"])
        self.add("y", "rate", "1", "independent", "two")
        out = self.check(**args)
        self.assertEqual(out["stop"], "complete")
        self.assertEqual(len(out["details"]["measure"]["complete_studies"]), 2)

    def test_mixed_studies_do_not_prove_a_full_replication(self):
        self.add("y", "time", "2", "independent", "two")
        out = self.check(entries=[self.entries[0], self.entries[-1]], minimum_studies=2)
        self.assertEqual(out["details"]["both"]["complete_studies"], [])
        self.assertNotEqual(out["brief"]["actions"]["both"], "supported")

    def test_revocation_and_scope(self):
        for key in vars(self.scope):
            self.current = replace(self.scope, **{key: "changed"})
            with self.assertRaises(PermissionError):
                self.check()
        self.assertFalse(self.reads)
        self.current = self.scope

        def revoke(ref):
            self.current = None
            return self.load(ref)

        with self.assertRaises(PermissionError):
            self.check(load=revoke)

    def test_stamps_index_and_budget(self):
        for kw in [dict(index_complete=False), dict(budget=3), dict(budget=True),
                   dict(entries=self.entries * 2), dict(minimum_studies=0),
                   dict(scores={("hidden", "r"): (1, 1)})]:
            with self.assertRaises(ValueError):
                self.check(**kw)
        self.assertFalse(self.reads)
        with self.assertRaisesRegex(ValueError, "stale_excerpt"):
            self.check(entries=[replace(self.entries[0], stamp="wrong")])
        self.rows[("a", "r")][1][0].pop("excerpt_stamp")
        with self.assertRaisesRegex(ValueError, "unbound_observation"):
            self.check()

    def test_transfer_is_optional_and_isolated(self):
        a, b = [entry.ref for entry in self.entries[:2]]
        rule = Pattern("overlap", (("delay", "延迟"), ("work", "工作")), ("available",),
                       ("blocked",), "compare", "different timing", "measure")
        params = dict(scope=self.scope, current=lambda: self.current, seed=a, allowed={a, b},
                      excerpts={a: ("compute", "delay work"), b: ("queue", "工作和延迟")},
                      pattern=rule, observed=["available"])
        out = discover(**params)
        self.assertEqual(out["state"], "hypothesis")
        self.assertFalse(out["actionable"])
        for kw in [dict(observed=[]), dict(observed=["available", "blocked"]),
                   dict(excerpts={a: ("compute", "delay work"), b: ("queue", "delay workload")})]:
            self.assertEqual(discover(**dict(params, **kw))["state"], "no_lead")
        with self.assertRaises(ValueError):
            discover(**dict(params, allowed={a}))
