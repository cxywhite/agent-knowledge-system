"""In-memory protocol checks, independent of the offline data evaluation."""
import unittest

from agent_knowledge.search.reading_budget import plan


class Budget(unittest.TestCase):
    def setUp(self):
        self.refs = [(key, "r") for key in "abcd"]
        self.args = dict(ordered=self.refs, allowed=set(self.refs), budget=10,
                         costs=dict(zip(self.refs, (3, 10, 4, 6))))

    def test_limit_and_missing(self):
        a, b, c, d = self.refs
        self.assertEqual(plan(**self.args)["refs"], [a, c])
        covers = {a: set(), b: {"x", "y"}, c: set(), d: {"x"}}
        result = plan(**self.args, missing={"x", "y"}, covers=covers)
        self.assertEqual((result["refs"], result["tokens"]), ([a, d], 9))
        self.assertEqual(plan(**self.args, missing=set(), covers=covers)["refs"], [a])

    def test_oversize_and_zero(self):
        for limit in (0, 2):
            out = plan(**dict(self.args, budget=limit))
            self.assertEqual(out, dict(refs=[], tokens=0, stop="oversize"))
        self.assertEqual(plan(**dict(self.args, budget=3))["stop"], "budget")

    def test_invalid_budget_scope_or_costs(self):
        for args in [dict(costs={}), dict(allowed=set()), dict(budget=True),
                     dict(missing={"x"}), dict(costs=dict.fromkeys(self.refs, False))]:
            with self.assertRaises(ValueError):
                plan(**dict(self.args, **args))
