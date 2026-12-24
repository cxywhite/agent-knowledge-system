"""In-memory protocol checks only. No store, model or evaluation data."""
import json
import unittest

from agent_knowledge.metrics.outcome_cost import summarize_outcomes


def task(key="private-a", expected=1):
    return dict(task_id=key, expected_calls=expected)


def call(key="private-call", owner="private-a"):
    return dict(call_id=key, task_id=owner, model="private-model",
                input_tokens=8, output_tokens=2, cached_tokens=5)


def receipt(key="private-receipt", owner="private-a", outcome="succeeded"):
    return dict(receipt_id=key, task_id=owner, knowledge_id="private-knowledge",
                revision="private-revision", outcome=outcome)


class OutcomeCostTests(unittest.TestCase):
    def test_replays_multiple_knowledge_and_failed_retry(self):
        tasks = [task(), task(), task("private-b", 2), task("private-c")]
        calls = [call(), call(), call("first", "private-b"), call("retry", "private-b"),
                 call("last", "private-c")]
        feedback = [receipt(), receipt(), dict(receipt("second"), knowledge_id="other"),
                    receipt("failure", "private-b", "failed"), receipt("last", "private-c")]
        before = json.dumps([tasks, calls, feedback])
        result = summarize_outcomes(tasks, calls, feedback)
        self.assertEqual(before, json.dumps([tasks, calls, feedback]))
        self.assertEqual(result, summarize_outcomes(tasks[::-1], calls[::-1], feedback[::-1]))
        self.assertEqual((result["duplicate_tasks"], result["duplicate_calls"],
                          result["duplicate_receipts"]), (1, 1, 1))
        self.assertEqual((result["accepted_tasks"], result["outcomes"]["failed"]), (2, 1))
        self.assertEqual((result["known_tokens"], result["tokens_per_accepted_task"]), (40, 20))
        self.assertNotIn("private-", json.dumps(result, allow_nan=False))
        self.assertNotIn("model_contributions", result)
        self.assertNotIn("success_rate", result)

    def test_unsettled_outcomes_and_zero_denominator(self):
        for state in ("unknown", "withdrawn", "inconclusive", "failed"):
            feedback = [] if state == "unknown" else [receipt(outcome=state)]
            result = summarize_outcomes([task()], [call()], feedback)
            self.assertEqual(result["outcomes"][state], 1)
            self.assertEqual(result["accepted_tasks"], 0)
            self.assertIsNone(result["tokens_per_accepted_task"])
            mixed = summarize_outcomes([task(), task("b", 0)], [call()],
                                       feedback + [receipt("extra", "b")])
            self.assertEqual(mixed["tokens_per_accepted_task"], 10 if state == "failed" else None)
        self.assertIsNone(summarize_outcomes([], [], [])["tokens_per_accepted_task"])
        zero = summarize_outcomes([task(expected=0)], [], [receipt()])
        self.assertEqual(zero["tokens_per_accepted_task"], 0)

    def test_receipt_collision_disqualifies_every_owner(self):
        feedback = [receipt(), receipt(owner="b"), receipt("other", "b")]
        tasks = [task(), task("b", 0)]
        result = summarize_outcomes(tasks, [call()], feedback)
        self.assertEqual(result, summarize_outcomes(tasks, [call()], feedback[::-1]))
        self.assertEqual((result["conflicting_receipts"], result["outcomes"]["conflict"]), (1, 2))
        self.assertEqual(result["accepted_tasks"], 0)
        self.assertIsNone(result["tokens_per_accepted_task"])

    def test_conflicting_bindings_and_orphan_feedback(self):
        for change in (dict(receipt(), revision="other"), dict(receipt(), knowledge_id="other"),
                       receipt(outcome="failed"), receipt("new", outcome="withdrawn"),
                       receipt("new", outcome="failed")):
            result = summarize_outcomes([task()], [call()], [receipt(), change])
            self.assertEqual(result["outcomes"]["conflict"], 1)
            self.assertEqual(result["accepted_tasks"], 0)
        result = summarize_outcomes([task()], [call()], [receipt(), receipt("new", "absent")])
        self.assertEqual(result["orphan_receipts"], 1)
        self.assertIsNone(result["tokens_per_accepted_task"])

    def test_cost_requires_complete_attribution(self):
        for tasks, calls in (([task()], []), ([task()], [call(), call("extra")]),
                             ([task()], [call(), call("other", None)]),
                             ([task()], [call(), call("other", "absent")]),
                             ([task()], [dict(call(), cached_tokens=None)]),
                             ([task()], [call(), dict(call(), output_tokens=1)]),
                             ([task(), task(expected=2)], [call()])):
            result = summarize_outcomes(tasks, calls, [receipt()])
            self.assertFalse(result["usage_complete"])
            self.assertIsNone(result["tokens_per_accepted_task"])

    def test_closed_inputs(self):
        for row in (None, {}, receipt(outcome="unknown"), dict(receipt(), revision=""),
                    dict(receipt(), receipt_id=None), dict(receipt(), note="private-note")):
            with self.assertRaises(ValueError) as error:
                summarize_outcomes([task()], [call()], [row])
            self.assertNotIn("private-", str(error.exception))
        with self.assertRaises(ValueError):
            summarize_outcomes([dict(task(), accepted=True)], [call()], [])
