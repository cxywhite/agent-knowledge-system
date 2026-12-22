"""One-hop retrieval counterexamples, entirely synthetic and in memory."""
import unittest

from agent_knowledge.search.association import suggest
from agent_knowledge.search.index import build_segment
from agent_knowledge.search.lookup import rank
from agent_knowledge.storage.safeio import KBError


def example():
    details = [
        ("workers", "多 Agent 协作变慢", "agents", "queue-contention", "concurrent"),
        ("bench", "设备并发压测吞吐与尾延迟", "hardware", "queue-contention", "shared-device"),
        ("network", "网络吞吐与尾延迟", "network", "queue-contention", "shared-uplink"),
        ("other", "多 Agent 协作变慢的用户反馈", "reports", "ratings", "concurrent"),
    ]
    rows, profiles = [], {}
    for key, title, domain, cause, needed in details:
        rows.append(dict(id=key, revision="v1", meta=dict(title=title)))
        profiles[key, "v1"] = dict(domain=domain, mechanisms=[cause], requires=[needed],
                                    excludes=["isolated"] if key == "bench" else [])
    return dict(segments=[build_segment(rows)], profiles=profiles, allowed=set(profiles),
                seed=("workers", "v1"), probe={"q": "并发压测吞吐与尾延迟"},
                observed=["concurrent", "shared-device"])


class AssociationTest(unittest.TestCase):
    def setUp(self):
        self.opts = example()

    def test_inherit_then_check_measurement(self):
        direct = rank(self.opts["segments"], self.opts["allowed"], {"q": "多 Agent 协作变慢"})
        self.assertEqual(direct[0]["id"], "workers")
        self.assertNotIn("bench", [x["id"] for x in direct])
        result = suggest(**self.opts)
        self.assertEqual((result["id"], result["state"]), ("bench", "hypothesis"))
        self.assertEqual(result["mechanisms"], ["queue-contention"])
        self.assertTrue(result["needs_verification"])
        self.assertFalse(result["actionable"] or result["semantic"])
        self.assertNotIn("body", result)

    def test_missing_context_conflict_and_no_mechanism(self):
        for facts in [[], ["concurrent"], ["shared-device"], self.opts["observed"]+["isolated"]]:
            self.assertEqual(suggest(**dict(self.opts, observed=facts))["state"], "no_lead")
        self.opts["profiles"]["workers", "v1"]["mechanisms"] = []
        self.assertEqual(suggest(**self.opts)["state"], "no_lead")

    def test_only_authorized_current_rows(self):
        self.opts["allowed"].discard(("bench", "v1"))
        self.opts["allowed"].add(("bench", "v2"))
        self.assertEqual(suggest(**self.opts)["state"], "no_lead")
        self.opts["allowed"].discard(self.opts["seed"])
        with self.assertRaises(KBError):
            suggest(**self.opts)

    def test_synthetic_vectors_are_not_evidence(self):
        vectors = {("bench", "v1"): [1, 0], ("network", "v1"): [1, 0]}
        semantic = dict(query=[1, 0], vectors=vectors, min_cosine=0.8)
        self.opts.update(probe=dict(q="saturation"), semantic=semantic)
        self.assertEqual(suggest(**dict(self.opts, semantic=None))["state"], "no_lead")
        result = suggest(**self.opts)
        self.assertTrue(result["semantic"] and not result["lexical"])
        self.assertEqual(result["id"], "bench")
        self.assertFalse(result["actionable"])
        self.opts["probe"]["must"] = ["AbsentTerm"]
        self.assertEqual(suggest(**self.opts)["state"], "no_lead")
        self.opts["probe"] = {"q": "saturation"}
        self.opts["allowed"].discard(("bench", "v1"))
        self.assertEqual(suggest(**self.opts)["state"], "no_lead")

    def test_fusion_and_bad_vectors(self):
        semantic = dict(query=[1, 0], vectors={("bench", "v1"): [1, 0]}, min_cosine=0.8)
        result = suggest(**self.opts, semantic=semantic)
        self.assertTrue(result["semantic"] and result["lexical"])
        for bad in ([0, 0], [1], [float("nan"), 1], ["x", 0], [False, 1]):
            with self.assertRaises(KBError):
                suggest(**self.opts, semantic=dict(semantic, query=bad))
        for value in (0, 2, None, False):
            with self.assertRaises(KBError):
                suggest(**self.opts, semantic=dict(semantic, min_cosine=value))
