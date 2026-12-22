"""Synthetic retrieval evaluation. All services and data stay in memory."""

from contextlib import nullcontext
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from agent_knowledge.search import evaluation
from agent_knowledge.search.evaluation import evaluate
from agent_knowledge.search.index import build_segment
from agent_knowledge.search.lookup import lookup
from agent_knowledge.storage.safeio import KBError
from tests.fixtures import block_io, uid


def sample(case_id="c1", **changes):
    item = dict(case_id=case_id, project="demo-a", source="fixture-a", split="dev",
                kind="technical", q="FROST_ERR", hints=["sensor"], must=["check"],
                expected=dict(id=uid(1), revision="a" * 64))
    item.update(changes)
    return item


def hit(**changes):
    item = dict(**sample()["expected"], title="synthetic-title", lifecycle="active",
                disputed=False, evidence="query", query_terms=1, hint_terms=0)
    item.update(changes)
    return item


def review(*matches):
    return dict(state="review", matches=list(matches), reference_only=True)


EMPTY = dict(state="no_candidate", matches=[], reference_only=True)


class Evaluation(unittest.TestCase):
    def setUp(self):
        block_io(self)

    def test_validate_all_before_calling_lookup(self):
        callback = Mock()
        item = sample()
        missing = [{k: v for k, v in item.items() if k != field} for field in item]
        invalid = [
            None, {}, sample(extra=True), sample(case_id="../unsafe"), sample(case_id=True),
            sample(project=" "), sample(source=[]), sample(kind="other"), sample(kind=[]),
            sample(split="test"), sample(q=""), sample(q="!!!"), sample(q="x" * 241),
            sample(q="\ud800"), sample(hints="x"), sample(hints=[True]), sample(hints=["x"] * 5),
            sample(must=("x",)), sample(must=["two words"]), sample(must=["x" * 41]),
            sample(expected={}), sample(expected=False), sample(expected=dict(id="id")),
            sample(expected=dict(id="", revision="v")), sample(expected=dict(id="id", revision=3)),
            sample(expected=dict(id="id", revision="v", extra=True)),
        ]
        for bad in missing + invalid:
            with self.subTest(case=bad), self.assertRaises(KBError):
                evaluate([sample("first"), bad], callback, split="dev")
        for cases, part in (((), "dev"), (None, "dev"), ([item], "all"), ([item], [])):
            with self.assertRaises(KBError):
                evaluate(cases, callback, split=part)
        with self.assertRaises(KBError):
            evaluate([item], None, split="dev")
        callback.assert_not_called()

    def test_duplicate_ids_and_either_group_crossing_splits(self):
        callback = Mock()
        other = sample("c2", project="demo-b", source="fixture-b", split="holdout")
        for conflict in (sample(), dict(other, case_id="c1"), dict(other, project="demo-a"),
                         dict(other, source="fixture-a"), dict(other, project="ＤＥＭＯ-A"),
                         dict(other, source="FIXTURE-A"), dict(other, hints=[None])):
            with self.subTest(conflict=conflict), self.assertRaises(KBError):
                evaluate([sample(), conflict], callback, split="dev")
        callback.assert_not_called()

    def test_request_isolation_split_selection_and_redaction(self):
        cases = [sample(), sample("c2", split="holdout", project="demo-b", source="fixture-b",
                                  q="synthetic-question", kind="paraphrase")]
        before = deepcopy(cases)
        seen = []

        def callback(request):
            seen.append(deepcopy(request))
            request["hints"].append("callback-mutation")
            request["must"].append("new-term")
            return review(hit())

        report = evaluate(cases, callback, split="holdout")
        self.assertEqual(seen, [dict(q="synthetic-question", hints=[], must=[]),
                                dict(q="synthetic-question", hints=["sensor"], must=["check"])])
        self.assertEqual(before, cases)
        self.assertEqual(report["scope"], "retrieval_candidates")
        self.assertFalse(report["adoption_evaluated"])
        self.assertEqual(report["case_count"], 1)
        self.assertEqual(set(report["by_kind"]), {"paraphrase"})
        row, = report["cases"]
        self.assertEqual(set(row), {"case_id", "initial", "supplemented"})
        self.assertEqual(row["case_id"], "c2")
        encoded = json.dumps(report, ensure_ascii=False, allow_nan=False)
        self.assertEqual(json.loads(encoded), report)
        for marker in ("synthetic-question", "sensor", "check", "demo-b", "fixture-b",
                       "synthetic-title", uid(1), "a" * 64, "FROST_ERR"):
            self.assertNotIn(marker, encoded)

    def test_original_ranks_exact_revisions_and_paired_changes(self):
        wrong = hit(revision="b" * 64)
        other = hit(id=uid(2), disputed=True)
        third = review(other, wrong, hit(evidence="both"))
        first = review(hit(evidence="exact"))
        fourth = review(wrong, other, hit(id=uid(3)), hit())
        cases = [sample("a", kind="alias"), sample("b", kind="paraphrase"), sample("c")]
        callback = Mock(side_effect=[third, first, first, fourth, review(wrong), third])
        report = evaluate(cases, callback, split="dev")
        for arm in ("initial", "supplemented"):
            self.assertEqual(report[arm]["top1"], 1)
            self.assertEqual(report[arm]["top3"], 2)
            self.assertEqual(report[arm]["evaluable_positives"], 3)
        self.assertEqual(report["paired"], dict(comparable=3, top1_gained=1, top1_lost=1,
                                                top3_gained=1, top3_lost=1))
        self.assertEqual(report["by_kind"]["alias"]["initial"]["top1"], 0)
        self.assertEqual(report["by_kind"]["alias"]["supplemented"]["top1"], 1)
        self.assertEqual([r["initial"]["rank"] for r in report["cases"]], [3, 1, None])
        self.assertEqual([r["supplemented"]["rank"] for r in report["cases"]], [1, None, 3])

    def test_blocked_candidates_never_score_or_promote_another_hit(self):
        for blocked in (hit(evidence="hints_only"), hit(disputed=True), hit(query_terms=0),
                        hit(lifecycle="superseded"), hit(lifecycle="deprecated")):
            with self.subTest(blocked=blocked):
                second = review(dict(blocked, id=uid(2)), hit())
                callback = Mock(side_effect=[review(blocked), second])
                report = evaluate([sample()], callback, split="dev")
                self.assertEqual(report["initial"]["top3"], 0)
                self.assertEqual(report["initial"]["blocked_candidates"], 1)
                self.assertEqual(report["supplemented"]["top1"], 0)
                self.assertEqual(report["supplemented"]["top3"], 1)
                self.assertEqual(report["cases"][0]["supplemented"]["rank"], 2)

    def test_negative_cases_count_once_and_separate_interference(self):
        cases = [sample(k, kind=k, expected=None)
                 for k in ("negation", "no_answer", "stale", "denied")]
        callback = Mock(side_effect=[
            review(hit(), hit(id=uid(2))), EMPTY,
            EMPTY, review(hit(evidence="hints_only")),
            review(hit(lifecycle="deprecated")), dict(state="review_required"),
            dict(state="unavailable"), dict(state="clarify"),
        ])
        report = evaluate(cases, callback, split="dev")
        a, b = report["initial"], report["supplemented"]
        self.assertEqual((report["positives"], report["negatives"]), (0, 4))
        self.assertEqual((a["negative_hits"], a["negative_with_matches"]), (1, 2))
        self.assertEqual((b["negative_hits"], b["negative_with_matches"]), (0, 1))
        self.assertEqual((a["abstentions"], a["unevaluable"], a["evaluable_negatives"]), (2, 1, 3))
        self.assertEqual((b["abstentions"], b["unevaluable"]), (4, 0))
        self.assertEqual(report["by_kind"]["denied"]["initial"]["states"], {"unavailable": 1})
        self.assertEqual(report["paired"]["comparable"], 3)
        self.assertEqual(a["top3"] + b["top3"], 0)

    def test_incomplete_failures_and_malformed_results_are_unscorable(self):
        invalid = [None, [], {"state": ["private-marker"]}, {"state": "private-marker"},
                   review(), review(hit(), hit()), review(hit(disputed=0)), review(None),
                   review(hit(evidence="private-marker")), review(hit(query_terms=True)),
                   dict(review(hit()), reference_only=False), dict(review(hit()), state="no_candidate"),
                   review({k: v for k, v in hit().items() if k != "lifecycle"})]
        failures = [dict(review(hit()), state="incomplete"), {"state": "budget_blocked"},
                    KBError("writer_busy", "private-marker"), KBError("private-marker"),
                    RuntimeError("private-marker")]
        cases = [sample(str(i)) for i in range(len(invalid) + len(failures))]
        callback = Mock(side_effect=[x for bad in invalid + failures for x in (bad, review(hit()))])
        report = evaluate(cases, callback, split="dev")
        a = report["initial"]
        self.assertEqual(a["states"], dict(invalid_result=len(invalid), incomplete=1,
                                           budget_blocked=1, writer_busy=1, lookup_error=2))
        self.assertEqual(a["unevaluable"], len(cases))
        self.assertEqual(a["abstentions"] + a["top3"] + a["evaluable_positives"], 0)
        self.assertEqual(report["supplemented"]["top1"], len(cases))
        self.assertEqual(report["paired"]["top3_gained"], 0)
        self.assertNotIn("private-marker", json.dumps(report))

    def test_nearest_rank_includes_failures_and_empty_terms_have_no_gain(self):
        cases = [sample(str(i), hints=[], must=[]) for i in range(20)]
        ticks = []
        for i in range(20, 0, -1):
            t = (20 - i) * 100
            ticks.extend((t, t + i, t + 30, t + 30 + 2 * i))
        callback = Mock(side_effect=[RuntimeError(), review(hit())] + [EMPTY, review(hit())] * 19)
        with patch.object(evaluation, "perf_counter_ns", side_effect=[t * 1_000_000 for t in ticks]):
            report = evaluate(cases, callback, split="dev")
        self.assertEqual(callback.call_count, 40)
        self.assertEqual(report["initial"]["latency_ms"], {"p50": 10, "p95": 19})
        self.assertEqual(report["supplemented"]["latency_ms"], {"p50": 20, "p95": 38})
        self.assertEqual(report["with_terms"], 0)
        self.assertEqual(report["paired"]["comparable"], 0)

    def test_empty_split_has_no_latency_samples(self):
        callback = Mock()
        report = evaluate([sample()], callback, split="holdout")
        callback.assert_not_called()
        self.assertEqual(report["cases"], [])
        self.assertEqual(report["by_kind"], {})
        self.assertEqual(report["initial"]["latency_ms"], {"p50": None, "p95": None})

    def test_existing_lookup_with_memory_only_projection(self):
        ref = sample()["expected"]
        key = (ref["id"], ref["revision"])
        entry = dict(**ref, meta=dict(title="FROST_ERR"), body="sensor check")
        segment = build_segment([entry])
        state = dict(snapshot=dict(incomplete=False), heads={key[0]: [key[1]]}, routes={},
                     entries={key: entry}, segments=[dict(ref="synthetic")],
                     index_content_generation=1, content_generation=1)
        service = SimpleNamespace(
            store=SimpleNamespace(locked=nullcontext), _state=lambda: state,
            _profile=lambda s: None, _visible=lambda s, e: True, _segment=lambda name: segment,
            _overlay=lambda s, e: dict(lifecycle="active", disputes=[]),
        )
        cases = [sample(), sample("c2", q="OTHER_FLAG", hints=["FROST_ERR"])]
        report = evaluate(cases, lambda request: lookup(service, request), split="dev")
        self.assertEqual(report["initial"]["states"], {"review": 1, "no_candidate": 1})
        self.assertEqual(report["supplemented"]["states"], {"review": 2})
        self.assertEqual(report["supplemented"]["blocked_candidates"], 1)
        self.assertEqual(report["supplemented"]["top1"], 1)
        state["content_generation"] = 2
        lagging = evaluate(cases, lambda request: lookup(service, request), split="dev")
        self.assertEqual(lagging["initial"]["states"], {"incomplete": 2})
        self.assertEqual(lagging["supplemented"]["unevaluable"], 2)
        self.assertEqual(lagging["supplemented"]["top3"], 0)
