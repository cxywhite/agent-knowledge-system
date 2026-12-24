"""Only synthetic fixtures. No live root, remote calls, or cleanup."""
import io
import unittest
from unittest.mock import patch

from agent_knowledge.records.service import Service
from agent_knowledge.search.caution import cautious, lines, replay, survey
from agent_knowledge.storage.safeio import KBError, canonical, inventory
from agent_knowledge.storage.store import Store
from tests.fixtures import block_io
from tests.records.test_service import fixture, request


class Trial(unittest.TestCase):
    def setUp(self):
        block_io(self, filesystem=False)
        self.store = Store.create(fixture())
        self.s = Service(self.store)
        item = request(body="比较滤芯寿命和维护间隔。")
        item["meta"].update(title="水箱维护周期", summary="滤芯寿命",
                            question_aliases=["多久维护一次水箱"])
        entry = self.s.submit(item)["entries"][0]
        self.ref = {k: entry[k] for k in ("id", "revision")}

    def query(self, q, **options):
        return cautious(self.s, canonical(dict(q=q, **options)))

    def test_missing_weak_or_exact(self):
        before = inventory(self.store.root)
        self.assertEqual(self.query("水箱维护周期")["state"], "review")
        self.assertEqual(self.query("多久维护一次水箱")["state"], "review")
        self.assertEqual(self.query("没有这种植物")["state"], "no_candidate")
        for q, hints in [("水箱维护时用哪种消毒剂", []), ("别的事", ["维护周期"])]:
            out = self.query(q, hints=hints)
            self.assertEqual(out["state"], "clarify")
            self.assertEqual(out["matches"], [])
        self.assertEqual(self.query("水箱维护周期", must=["消毒剂"])["state"], "no_candidate")
        self.assertEqual(inventory(self.store.root), before)

    def test_title_overlap_leads_and_wrong_hints(self):
        noise = "水箱维护周期的英文缩写"
        self.assertEqual(self.query(noise)["state"], "clarify")
        self.assertNotIn("lead", self.query(noise))
        vague = dict(q="这个桶还要等几天", hints=["水箱", "维护周期"])
        result = cautious(self.s, canonical(vague))
        self.assertEqual(result["state"], "clarify")
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["lead"]["revision"], self.ref["revision"])
        self.assertNotIn("body", result["lead"])
        cases = [dict(request=vague, expected=self.ref),
                 dict(request=dict(vague, q="苹果树什么时候修枝"), expected=None)]
        scores = replay(self.s, cases)["scores"]["cautious"]
        self.assertEqual((scores["top3"], scores["negative_hits"]), (0, 0))
        self.assertEqual((scores["positive_leads"], scores["negative_leads"]), (1, 1))

    def test_incomplete_is_never_negative(self):
        self.s.submit(request("b"), auto_index=False)
        self.assertEqual(self.query("水箱维护周期")["state"], "incomplete")
        with self.assertRaises(KBError):
            replay(self.s)

    def test_conflict_and_obsolete(self):
        for control in [dict(lifecycle="active", disputes=["disputed"]),
                        dict(lifecycle="deprecated", disputes=[])]:
            self.s.maintenance_control(self.ref["id"], control)
            self.assertEqual(self.query("水箱维护周期")["state"], "review_required")
            self.assertEqual(replay(self.s)["positives"], 0)

    def test_alias_page_and_frozen_labels(self):
        self.s.submit(request("no-alias"))
        summary = replay(self.s)
        self.assertEqual((summary["positives"], summary["missing_alias"]), (1, 1))
        self.assertTrue(replay(self.s, limit=1)["more"])
        self.assertEqual(replay(self.s, start=2)["positives"], 0)
        cases = [dict(request=dict(q="滤芯寿命"), expected=self.ref),
                 dict(request=dict(q="水箱维护时用哪种消毒剂"), expected=None)]
        stats = replay(self.s, cases)
        self.assertEqual(stats["scores"]["baseline"]["negative_hits"], 1)
        self.assertEqual(stats["scores"]["cautious"]["negative_hits"], 0)
        self.assertEqual(stats["scores"]["cautious"]["top1"], 1)
        self.assertNotIn(self.ref["id"], str(stats))
        with self.assertRaises(KBError):
            replay(self.s, cases + cases)
        cases[0]["expected"] = dict(self.ref, revision="0"*64)
        with self.assertRaises(KBError):
            replay(self.s, cases)

    def test_refuses_mixed_snapshots(self):
        from agent_knowledge.search.lookup import lookup
        def concurrent(service, query):
            out = lookup(service, query)
            service.submit(request("other"))
            return out
        with patch("agent_knowledge.search.caution.lookup", concurrent):
            with self.assertRaises(KBError) as caught:
                replay(self.s)
        self.assertEqual(caught.exception.code, "changed_snapshot")

    def test_closed_survey(self):
        row = dict(client="codex", rating=2, outcome="unused", issue="noise", suggest="filter")
        out = survey([row, dict(row, client="dsh")])
        self.assertEqual(out["distribution"]["issue"], {"noise": 2})
        for bad in [dict(row, rating=True), dict(row, rating=0), dict(row, query="hidden"),
                    dict(row, issue="unknown")]:
            with self.assertRaises(KBError):
                survey([bad])
        for raw in [b'{"a":1,"a":2}', b'{}\n'*65, b'x'*4097, b'']:
            with self.assertRaises(KBError):
                lines(io.BytesIO(raw))
