"""Synthetic, in-memory request accounting. No store or model access."""
import json
import unittest
from hashlib import sha256

from agent_knowledge.metrics.task_cost import summarize


def task(key="private-task", expected=1, accepted=True):
    return dict(task_id=key, accepted=accepted, expected_calls=expected)


def call(key="private-call", owner="private-task", model="private-model", inp=10, out=2, cache=8):
    return dict(call_id=key, task_id=owner, model=model,
                input_tokens=inp, output_tokens=out, cached_tokens=cache)


class TaskCostTests(unittest.TestCase):
    def assert_withheld(self, result):
        self.assertIsNone(result["tokens_per_accepted_task"])
        self.assertIsNone(result["model_contributions"])

    def test_batch_cost_replays_and_privacy(self):
        tasks = [task(expected=2), task("second"), task("failed", 2, False), task(expected=2)]
        calls = [call(), call("follow-up", model="other"), call("second-call", "second"),
                 call("failure", "failed", "other", 30, 2), call("retry", "failed", "other", 5, 0, 5),
                 call(), call("unknown", None, inp=80)]
        before = json.dumps([tasks, calls])
        result = summarize(tasks, calls)
        self.assertEqual(json.dumps([tasks, calls]), before)
        self.assertEqual(result, summarize(tasks[::-1], calls[::-1]))
        self.assertEqual(result, {
            "tasks": 3, "accepted_tasks": 2, "success_rate": 2 / 3,
            "expected_calls": 5, "calls": 6, "attributed_calls": 5,
            "duplicate_tasks": 1, "duplicate_calls": 1,
            "conflicting_tasks": 0, "conflicting_calls": 0,
            "missing_calls": 0, "extra_calls": 0, "missing_usage_calls": 0,
            "orphan_calls": 0, "orphan_tokens": 0,
            "unattributed_calls": 1, "unattributed_tokens": 82,
            "known_tokens": 73, "usage_complete": True, "tokens_per_accepted_task": 36.5,
            "model_contributions": {sha256(b"private-model").hexdigest(): 12,
                                    sha256(b"other").hexdigest(): 24.5},
        })
        encoded = json.dumps(result, allow_nan=False)
        self.assertNotIn("private-", encoded)
        self.assertEqual(json.loads(encoded), result)

    def test_per_task_gaps_do_not_cancel(self):
        result = summarize([task(), task("failed", 1, False)], [call(), call("extra")])
        self.assertEqual((result["missing_calls"], result["extra_calls"]), (1, 1))
        self.assertEqual(result["known_tokens"], 24)
        self.assert_withheld(result)
        self.assert_withheld(summarize([task()], []))
        self.assert_withheld(summarize([task()], [call(), call("extra")]))

    def test_missing_counters(self):
        for field in ("input_tokens", "output_tokens", "cached_tokens"):
            absent = {k: v for k, v in call().items() if k != field}
            for row in (absent, dict(absent, **{field: None})):
                result = summarize([task()], [row])
                self.assertEqual(result["missing_usage_calls"], 1)
                self.assertEqual(result["missing_calls"], 0)
                self.assertEqual(result["known_tokens"], 12 if field == "cached_tokens" else 0)
                self.assert_withheld(result)

    def test_orphan_is_separate_from_unassigned(self):
        result = summarize([task()], [call(), call("x", "absent", out=3), call("y", None)])
        self.assertEqual((result["orphan_calls"], result["orphan_tokens"]), (1, 13))
        self.assertEqual((result["known_tokens"], result["unattributed_tokens"]), (12, 12))
        self.assert_withheld(result)

    def test_conflicts_never_choose_a_winner(self):
        for change in (task(accepted=False), task(expected=2)):
            rows = [task(), task(), change]
            result = summarize(rows, [call()])
            self.assertEqual(result, summarize(rows[::-1], [call()]))
            self.assertEqual((result["conflicting_tasks"], result["duplicate_tasks"]), (1, 1))
            for field in ("accepted_tasks", "expected_calls", "success_rate"):
                self.assertIsNone(result[field])
            self.assert_withheld(result)
        for change in (call(owner=None), call(model="other"), call(out=9), call(cache=0)):
            rows = [call(), change, change]
            result = summarize([task()], rows)
            self.assertEqual(result, summarize([task()], rows[::-1]))
            self.assertEqual((result["conflicting_calls"], result["duplicate_calls"]), (1, 1))
            self.assertEqual(result["known_tokens"], 0)
            self.assert_withheld(result)

    def test_zero_denominator_and_explicit_zero(self):
        self.assert_withheld(summarize([], []))
        result = summarize([task(accepted=False)], [call()])
        self.assertEqual((result["success_rate"], result["known_tokens"]), (0, 12))
        self.assert_withheld(result)
        self.assertEqual(summarize([task(expected=0)], [])["tokens_per_accepted_task"], 0)
        self.assertEqual(summarize([task()], [call(inp=0, out=0, cache=0)])["known_tokens"], 0)

    def test_invalid_counts_and_overflow(self):
        limit = 2**53 - 1
        for bad in (False, True, -1, 1.0, "1", float("nan"), float("inf"), limit + 1):
            with self.assertRaises(ValueError):
                summarize([task(expected=bad)], [])
            for field in ("input_tokens", "output_tokens", "cached_tokens"):
                with self.assertRaises(ValueError):
                    summarize([task()], [call(), dict(call(), **{field: bad})])
        self.assertEqual(summarize([task()], [call(inp=limit, out=0)])["known_tokens"], limit)
        with self.assertRaises(ValueError):
            summarize([task()], [call(cache=11)])
        with self.assertRaises(ValueError):
            summarize([task()], [call(inp=limit)])
        with self.assertRaises(ValueError):
            summarize([task(expected=2)], [call(inp=limit, out=0), call("extra")])
        with self.assertRaises(ValueError):
            summarize([task(expected=limit), task("extra")], [])
        with self.assertRaises(ValueError):
            summarize([task(expected=limit), task("extra"), task("x"), task("x", 2)], [])

    def test_closed_request_schema_and_safe_errors(self):
        for extra in (dict(source="relay-hour"), dict(source="codex-turn"), dict(cumulative=True),
                      dict(total_tokens=12), dict(snapshot="day"), dict(requests=1)):
            with self.assertRaises(ValueError):
                summarize([task()], [dict(call(), **extra)])
        for tasks, calls in (((), []), ([], {}), ([None], []), ([], [{}]), ([task(accepted=1)], []),
                             ([task(expected=None)], []), ([task("")], []), ([], [call(key=1)]),
                             ([], [call(owner=" ")]), ([], [call(model="private-\ud800")])):
            with self.assertRaises(ValueError) as error:
                summarize(tasks, calls)
            self.assertNotIn("private-", str(error.exception))
