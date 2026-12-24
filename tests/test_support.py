"""Synthetic support judgments. No store, retrieval service or model."""
from copy import deepcopy
import unittest

from agent_knowledge.search.support import assess_support


SCOPE = {"batch": "spring", "unit": "people"}
TOTAL = {"left": "100", "right": "100", "overlap": "20"}


def fragment(fact="overlap", value="20", **changes):
    row = dict(subject="survey", fact=fact, kind="direct", conditions=SCOPE.copy(),
               value=value, source_id="sheet", evidence_id="cell-" + fact)
    return row | changes


def judge(rows, **changes):
    request = dict(subject="survey", conditions=SCOPE.copy(), index_complete=True,
                   requirements={"shared": {"overlap": "20"}})
    return assess_support(fragments=rows, **(request | changes))


class SupportTest(unittest.TestCase):
    def test_conjunction_and_partial_answer(self):
        required = {"equal_groups": {"left": "100", "right": "100"}, "unique_180": TOTAL}
        rows = [fragment("left", "100"), fragment("right", "100", source_id="register")]
        result = judge(rows, requirements=required)
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["supported"], ["equal_groups"])
        self.assertEqual(result["missing"], {
            "unique_180": {"overlap": {"expected": "20", "reason": "missing_fact"}}})
        self.assertEqual(result["evidence"]["right"]["100"], [("register", "cell-right")])

        result = judge(rows + [fragment(score=0)], requirements=required)
        self.assertEqual(result["state"], "sufficient")
        self.assertEqual(result["supported"], ["equal_groups", "unique_180"])
        self.assertEqual(result["missing"], {})

    def test_explicit_negative_and_counterexample(self):
        result = judge([fragment(value="0")], requirements={
            "disjoint": {"overlap": "0"}, "shared": {"overlap": "20"}})
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["supported"], ["disjoint"])
        self.assertEqual(result["missing"]["shared"]["overlap"]["reason"], "counterexample")
        self.assertIn("0", result["evidence"]["overlap"])

    def test_conflict_keeps_both_sources_without_votes_or_ranking(self):
        a = fragment(score=1, model_score=1)
        b = fragment(value="25", source_id="audit", evidence_id="recount", score=0)
        result = judge([a] * 100 + [b])
        self.assertEqual(result, judge([b, a]))
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["supported"], [])
        self.assertEqual(result["missing"]["shared"]["overlap"]["reason"], "conflict")
        self.assertEqual(result["evidence"]["overlap"], {
            "20": [("sheet", "cell-overlap")], "25": [("audit", "recount")]})

    def test_unrelated_fact_wrong_object_and_empty_results(self):
        for rows in ([], [fragment("length", model_score=1)],
                     [fragment(subject="survey-2", score=1)]):
            with self.subTest(rows=rows):
                result = judge(rows)
                self.assertEqual(result["state"], "none")
                self.assertEqual(result["supported"], [])
                self.assertEqual(result["evidence"], {})
                self.assertEqual(result["leads"], {})

    def test_different_batch_neither_completes_nor_contradicts(self):
        other = fragment(conditions=dict(SCOPE, batch="summer"))
        rows = [fragment("left", "100"), fragment("right", "100"), other]
        result = judge(rows, requirements={"unique_180": TOTAL})
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["supported"], [])
        lead = result["leads"]["overlap"][0]
        self.assertEqual(lead["reason"], "other_conditions")
        self.assertEqual((lead["expected"]["batch"], lead["actual"]["batch"]), ("spring", "summer"))
        self.assertEqual(judge([fragment(), dict(other, value="25")])["state"], "sufficient")

    def test_unknown_scope_does_not_broaden_or_hide_possible_conflicts(self):
        for scope in (None, {}, {"unit": "people"}, dict(SCOPE, region="north")):
            with self.subTest(scope=scope):
                row = fragment(conditions=scope, source_id="audit")
                self.assertEqual(judge([row])["state"], "related")
                result = judge([fragment(), dict(row, value="25")])
                self.assertEqual(result["supported"], [])
                gap = result["missing"]["shared"]["overlap"]
                self.assertEqual(gap["reason"], "unresolved_counterexample")

    def test_incomplete_references_cannot_be_spliced(self):
        rows = [fragment(source_id=None), fragment(evidence_id=None), fragment(value=None)]
        result = judge(rows)
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["evidence"], {})
        self.assertEqual([r["missing"] for r in result["leads"]["overlap"]],
                         [["source_id"], ["evidence_id"], ["value"]])

    def test_unverified_counterexample_only_blocks_the_affected_conclusion(self):
        rows = [fragment(), fragment("left", "100"),
                fragment(value="25", source_id="audit", evidence_id=None)]
        result = judge(rows, requirements={"size": {"left": "100"}, "shared": {"overlap": "20"}})
        self.assertEqual(result["state"], "related")
        self.assertEqual(result["supported"], ["size"])
        self.assertEqual(result["missing"]["shared"]["overlap"]["reason"],
                         "unresolved_counterexample")
        self.assertEqual(result["evidence"]["overlap"], {"20": [("sheet", "cell-overlap")]})
        lead = result["leads"]["overlap"][0]
        self.assertEqual((lead["source_id"], lead["missing"]), ("audit", ["evidence_id"]))

    def test_high_scoring_method_analogy_hint_and_prediction_are_only_leads(self):
        for kind in ("method", "analogy", "hint", "model"):
            with self.subTest(kind=kind):
                row = fragment(kind=kind, model_score=1, score=999)
                result = judge([row])
                self.assertEqual(result["state"], "related")
                self.assertEqual(result["evidence"], {})
                self.assertEqual(result["leads"]["overlap"][0]["reason"], kind)
                gap = result["missing"]["shared"]["overlap"]
                self.assertEqual(gap["reason"], "needs_direct_evidence")
                self.assertEqual(judge([fragment(), dict(row, value="25")])["state"], "sufficient")

    def test_index_failure_blocks_both_absence_and_positive_judgments(self):
        for status in (False, None, 1, "incomplete", "unavailable"):
            for rows in ([], [fragment()]):
                with self.subTest(status=status, rows=rows):
                    with self.assertRaisesRegex(ValueError, "index_not_complete"):
                        judge(rows, index_complete=status)

    def test_reject_ambiguous_inputs_and_empty_requirements(self):
        for changes in (dict(requirements={}), dict(requirements={"empty": {}}),
                        dict(subject=" "), dict(conditions={}), dict(conditions={"unit": True})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                judge([], **changes)
        for row in (fragment(kind="guess"), fragment(verified=True), fragment(value=True),
                    fragment(conditions={"batch": ""}), fragment(evidence_id=" ")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                judge([row])

    def test_inputs_and_output_are_detached(self):
        rows = [fragment(), fragment(conditions={"unit": "people"})]
        before = deepcopy(rows)
        result = judge(rows)
        result["leads"]["overlap"][0]["actual"]["unit"] = "records"
        self.assertEqual(rows, before)
