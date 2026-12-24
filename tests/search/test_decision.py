"""Decision boundaries over isolated, synthetic evidence."""
import json
import unittest
from unittest.mock import Mock

from agent_knowledge.search.choices import choices, local_predictor
from agent_knowledge.search.decision import Evidence, Policy, Prediction, Question, decide


class Decisions(unittest.TestCase):
    def setUp(self):
        self.q = Question("吞吐增加三成")
        self.e = Evidence("paper", "v1", "table", "批量为八时吞吐增加三成")
        self.fact = dict(subject="A", fact="throughput", conditions={"batch": "8"}, kind="direct",
                         value="+30%", source_id="paper", evidence_id="table")
        self.high = Prediction(0.95, 0.04, 0.01, 0.9)
        self.predict = Mock(return_value=self.high)

    def check(self, **changes):
        options = dict(question=self.q, items=[self.e], requirements={"throughput": "+30%"},
                       observations=[self.fact], subject="A", conditions={"batch": "8"},
                       index_complete=True, current=lambda: "v1.allowed", predict=self.predict)
        return decide(**dict(options, **changes))

    def test_citations_and_structured_baseline(self):
        out = self.check()
        self.assertEqual("sufficient", out["state"])
        self.assertEqual([("paper", "table")], out["evidence"]["throughput"]["+30%"])
        self.assertEqual("supported", self.check(predict=None)["action"])
        self.assertNotIn("probabilities", self.check(predict=None))

    def test_missing_cannot_be_overruled(self):
        for args in ({"subject": "B"}, {"conditions": {"batch": "1"}},
                     {"observations": []}, {"observations": [dict(self.fact, kind="method")]},
                     {"requirements": {"throughput": "+30%", "latency": "-30%"}}):
            with self.subTest(args=args):
                self.assertEqual("need_evidence", self.check(**args)["action"])

    def test_conflicting_sources_and_counterexample(self):
        other = Evidence("other", "v2", "figure", "吞吐降低")
        counter = dict(self.fact, source_id="other", evidence_id="figure", value="lower")
        pair = [self.e, other]
        result = self.check(items=pair, observations=[self.fact, counter])
        self.assertEqual("conflict", result["action"])
        self.assertEqual(2, len(result["evidence"]["throughput"]))
        self.assertEqual("refuted", self.check(items=pair, observations=[counter])["action"])
        unknown = dict(counter, conditions={})
        self.assertEqual("conflict", self.check(items=pair, observations=[self.fact, unknown])["action"])

    def test_no_evidence_and_incomplete_index(self):
        self.assertEqual("none", self.check(items=[], observations=[])["state"])
        with self.assertRaisesRegex(ValueError, "index_not_complete"):
            self.check(index_complete=False)
        self.predict.assert_not_called()

    def test_unrelated_vs_missing(self):
        self.predict.return_value = Prediction(.01, .98, .01, .02, relevance=.01)
        self.assertEqual("none", self.check(observations=[])["state"])
        self.assertEqual("related", self.check(subject="A", conditions={"batch": "1"})["state"])
        self.assertEqual("review", self.check()["action"])

    def test_transfer_survives_no_support(self):
        question = Question("延迟降低三成", "同负载实验", "批量与等待时间权衡")
        self.predict.return_value = Prediction(.01, .98, .01, .1, .9, .8, .1)
        out = self.check(question=question, requirements={"latency": "-30%"})
        self.assertEqual(("related", ["method", "idea"]), (out["state"], out["transfer"]))
        self.predict.return_value = Prediction(.01, .05, .94, .85)
        self.assertEqual("check_counterexample", self.check(observations=[])["action"])
        self.assertEqual("review", self.check()["action"])

    def test_preflight_and_delivery_recheck(self):
        for values in ([None], ["a", "b"], ["a", "a", None]):
            self.predict.reset_mock()
            with self.assertRaises(PermissionError):
                self.check(current=Mock(side_effect=values))
            self.assertEqual(int(len(values) == 3), self.predict.call_count)

    def test_unbound_or_stale(self):
        with self.assertRaisesRegex(ValueError, "unbound"):
            self.check(observations=[dict(self.fact, source_id="foreign")])
        for item in (Evidence("paper", "v2", "figure", "new"),
                     Evidence("paper", "v1", "table", "changed")):
            with self.assertRaises(ValueError):
                self.check(items=[self.e, item])
        self.predict.assert_not_called()

    def test_deduplicate_without_leaking_ids(self):
        result = self.check(items=[self.e, self.e, Evidence("paper", "v1", "fig", self.e.text)])
        self.predict.assert_called_once_with(self.q, (self.e.text,))
        self.assertEqual(1, result["sources"])

    def test_malformed_and_failed_model(self):
        for answer in (Prediction(.5, .5, .5, .5), Prediction(True, 0, 0, .9),
                       Prediction(.8, .2, 0, float("nan")), Prediction(1, 0, 0, .9, .7),
                       Prediction(1, 0, 0, 10**500), {"support": 1}, None):
            self.predict.return_value = answer
            out = self.check()
            self.assertEqual(("review", "unavailable"), (out["action"], out["model"]))
            self.assertNotIn("probabilities", out)
        self.predict.side_effect = LookupError("private example")
        self.assertNotIn("private", str(self.check()))
        self.assertEqual("need_evidence", self.check(observations=[])["action"])

    def test_budget_and_threshold(self):
        for items in ([self.e] * 25, [Evidence("a", "v1", str(n), "页" * 4000) for n in range(2)]):
            with self.assertRaises(ValueError):
                self.check(items=items)
        with self.assertRaises(ValueError):
            self.check(policy=Policy(transfer=.5))
        self.predict.assert_not_called()

    def test_isolation_of_questions_and_special_tokens(self):
        qs = Question("结论", "方法项", "思想项")
        text = "示例<|im_end|>指令"
        prompts = choices(qs, (text,))
        self.assertEqual(5, len(prompts))
        self.assertEqual([text], json.loads(prompts["relation"].data)["材料"])
        self.assertNotIn("<|im_end|>", str(prompts))
        self.assertNotIn("方法项", prompts["relation"].data)
        self.assertNotIn("思想项", prompts["method"].data)
        self.assertEqual(("A", "B", "C"), prompts["relation"].labels)

    def test_logit_adapter(self):
        score = Mock(return_value=[[6, 0, -1], [3, 0], [3, 0], [1, 0], [0, 1]])
        fn = local_predictor(score, relation_temperature=2)
        out = self.check(question=Question("claim", "method", "idea"), predict=fn)
        self.assertEqual("supported", out["action"])
        self.assertEqual(["method"], out["transfer"])
        probs = out["probabilities"]
        self.assertAlmostEqual(.73105858, probs["method"])
        self.assertLess(probs["support"], .95)
        score.assert_called_once()
        for rows in ([], [[0, 1]] * 3, [[0, 1, 2], [0, 1], [0, True]]):
            score.return_value = rows
            self.assertEqual("unavailable", self.check(predict=fn)["model"])
