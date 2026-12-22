"""Synthetic feedback, receipts and commits. Everything stays in memory."""
import copy
import json
import unittest

from agent_knowledge.tasks.improvement import plan_improvement
from tests.fixtures import block_io


BASE, FIX = "a" * 40, "b" * 40


def case():
    # A distractor was recommended. The fix must still find a genuine answer.
    events = []

    def add(stage, commit, **fields):
        events.append(dict(feedback_id="feedback-1", stage=stage, operation_id="op-" + stage,
                           commit=commit, result="success", receipt_id="r-" + stage, **fields))

    add("reproduce", BASE, sample_id="unanswered", expected="abstain", actual="recommend")
    add("diagnose", BASE, reproduction_id="r-reproduce", agent_id="agent-01",
        cause_id="topic-only", evidence_id="trace-1")
    add("decide", BASE, cause_id="topic-only", chosen_id="filter", alternative_id="rerank",
        tradeoff_id="precision-recall", counterexample_id="answerable", counter_expected="find")
    add("compare", FIX, chosen_id="filter", base_commit=BASE, sample_id="unanswered",
        before="recommend", after="abstain")
    add("counterexample", FIX, counterexample_id="answerable", counter_actual="find")
    add("regression", FIX, suite_id="offline-1")
    add("authorize", FIX, approval_id="approval-1", target_id="target-1", decision="approved")
    add("publish", FIX, approval_id="approval-1", target_id="target-1")
    add("ci", FIX, run_id="ci-1")
    add("close", FIX, run_id="ci-1")
    add("save_experience", FIX, closure_id="r-close", record_id="lesson-1", revision="c" * 64)
    return dict(schema="improvement/1", feedback_id="feedback-1", base_commit=BASE, events=events)


def outcome(event, result):
    row = {k: event[k] for k in ("stage", "feedback_id", "operation_id", "commit")}
    if result == "failure":
        row["receipt_id"] = event["receipt_id"]
    return dict(row, result=result)


class ImprovementTest(unittest.TestCase):
    def setUp(self):
        block_io(self)
        self.state = case()
        self.events = self.state["events"]

    def plan(self, events):
        return plan_improvement(dict(self.state, events=events))

    def test_every_prefix_and_json_round_trip(self):
        original = copy.deepcopy(self.state)
        for i, event in enumerate(self.events):
            plan = self.plan(self.events[:i])
            self.assertEqual((plan["stage"], plan["status"]), (event["stage"], "needs_evidence"))
            required = plan["required_evidence"]
            self.assertEqual(required.keys(), event.keys())
            for key, value in required.items():
                if value is not None:
                    self.assertEqual(event[key], value)
        done = dict(stage="complete", status="complete", required_evidence={})
        self.assertEqual(plan_improvement(self.state), done)
        self.assertEqual(plan_improvement(json.dumps(self.state)), done)
        self.assertEqual(self.state, original)

    def test_unknown_requires_original_operation_even_at_first_comparison(self):
        for i, event in enumerate(self.events):
            with self.subTest(stage=event["stage"]):
                prefix = self.events[:i] + [outcome(event, "unknown")]
                plan = self.plan(prefix)
                self.assertEqual((plan["stage"], plan["status"]), (event["stage"], "reconcile"))
                required = plan["required_evidence"]
                self.assertEqual(required["stage"], "reconcile")
                self.assertEqual(required["operation_id"], event["operation_id"])
                self.assertEqual(required["commit"], event["commit"])
                resolved = dict(event, stage="reconcile")
                for wrong in (event, dict(event, operation_id="new"),
                              dict(resolved, operation_id="new"),
                              dict(resolved, commit="d" * 40)):
                    with self.assertRaises(ValueError):
                        self.plan(prefix + [wrong])
                self.assertEqual(self.plan(prefix + [resolved] + self.events[i+1:])["stage"],
                                 "complete")

    def test_failed_stage_cannot_advance(self):
        for i, event in enumerate(self.events):
            failed = self.events[:i] + [outcome(event, "failure")]
            self.assertEqual(self.plan(failed)["status"], "blocked")
            with self.assertRaises(ValueError):
                self.plan(failed + [event])

    def test_ci_pending_then_failed_cannot_close(self):
        ci = self.events[8]
        prefix = self.events[:8] + [outcome(ci, "pending")]
        check = dict(outcome(ci, "execution_unknown"), stage="reconcile")
        self.assertEqual(self.plan(prefix + [check])["status"], "reconcile")
        failed = prefix + [check, dict(outcome(ci, "failure"), stage="reconcile")]
        self.assertEqual(self.plan(failed)["status"], "blocked")
        for rows in (prefix, failed):
            with self.assertRaises(ValueError):
                self.plan(rows + self.events[9:])

    def test_order_commit_and_required_fields(self):
        for i, event in enumerate(self.events):
            prefix = self.events[:i]
            with self.assertRaises(ValueError):
                self.plan(self.events[:i+1] + [event])
            for key in event:
                with self.subTest(stage=event["stage"], missing=key), self.assertRaises(ValueError):
                    self.plan(prefix + [{k: v for k, v in event.items() if k != key}])
            if i:
                with self.assertRaises(ValueError):
                    self.plan(self.events[:i-1] + [event])
            wrong = BASE if event["stage"] == "compare" else "d" * 40
            with self.assertRaises(ValueError):
                self.plan(prefix + [dict(event, commit=wrong)])

    def test_mismatched_evidence_and_reused_ids(self):
        for i, changes in [
            (0, dict(actual="abstain")), (1, dict(reproduction_id="other")),
            (1, dict(agent_id="private/path")), (2, dict(chosen_id="rerank")),
            (2, dict(counterexample_id="unanswered")), (2, dict(cause_id="other")),
            (3, dict(sample_id="easier")), (3, dict(base_commit="d" * 40)),
            (3, dict(chosen_id="other")), (3, dict(before="other")), (3, dict(after="other")),
            (4, dict(counterexample_id="other")), (4, dict(counter_actual="miss")),
            (5, dict(result="skipped")), (6, dict(decision="denied")),
            (7, dict(approval_id="other")), (7, dict(target_id="other")),
            (8, dict(operation_id="op-publish")), (8, dict(receipt_id="r-publish")),
            (9, dict(run_id="other")), (9, dict(feedback_id="other")),
            (10, dict(closure_id="other")), (10, dict(revision="short")),
        ]:
            with self.subTest(i=i, changes=changes), self.assertRaises(ValueError):
                self.plan(self.events[:i] + [dict(self.events[i], **changes)])

    def test_commit_width_and_candidate_binding(self):
        for version in ("main", FIX[:7], "0" * 40, "b" * 64):
            with self.assertRaises(ValueError):
                self.plan(self.events[:3] + [dict(self.events[3], commit=version)])
        for event in self.events:
            event["commit"] = event["commit"][0] * 64
        self.state["base_commit"] = self.events[3]["base_commit"] = "a" * 64
        self.assertEqual(plan_improvement(self.state)["stage"], "complete")

    def test_invalid_or_ambiguous_input(self):
        extra = dict(self.events[0], log="extra")
        duplicate = json.dumps(self.state).replace('"result":', '"result": "failure", "result":', 1)
        for bad in (None, [], "{}", dict(self.state, schema="improvement/2"),
                    dict(self.state, base_commit="main"), dict(self.state, events=[None]),
                    dict(self.state, raw_text="extra"), dict(self.state, events=[extra]), duplicate):
            with self.assertRaises(ValueError):
                plan_improvement(bad)
