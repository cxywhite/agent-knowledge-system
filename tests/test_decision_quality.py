"""Synthetic in-memory classification, calibration and target decisions."""
import math
import unittest

from agent_knowledge.metrics.decision_quality import evaluate, fit_temperature, probabilities


class DecisionQualityTests(unittest.TestCase):
    def test_softmax_temperature_and_shift(self):
        row = (2 * math.log(2), 0, 2 * math.log(3))
        for offset in (0, 10000, -10000):
            probs = probabilities([x + offset for x in row], 2)
            self.assertAlmostEqual(sum(probs), 1)
            for actual, expected in zip(probs, (2 / 6, 1 / 6, 3 / 6), strict=True):
                self.assertAlmostEqual(actual, expected, places=11)
        self.assertEqual(probabilities((0, 0)), [0.5, 0.5])

    def test_multiclass_scores_and_first_index_tie(self):
        # Probabilities are uniform, then (1/4, 1/2, 1/4).
        result = evaluate([[0, 0, 0], [0, math.log(2), 0]], [0, 2])
        self.assertEqual((result["samples"], result["correct"], result["accuracy"]), (2, 1, 0.5))
        self.assertAlmostEqual(result["brier"], (2 / 3 + 7 / 8) / 2)
        self.assertAlmostEqual(result["nll"], (math.log(3) + math.log(4)) / 2)
        self.assertAlmostEqual(result["ece"], (2 / 3 + 0.5) / 2)

    def test_ece_groups_before_taking_absolute_error(self):
        rows = [[math.log(p), math.log(1 - p)] for p in (0.71, 0.79, 0.95)]
        result = evaluate(rows, [0, 1, 0], target=1)
        self.assertAlmostEqual(result["ece"], (abs(0.71 + 0.79 - 1) + abs(0.95 - 1)) / 3)

    def test_target_threshold_is_inclusive_and_independent_of_argmax(self):
        rows = [[0, 0], [2, 0], [0, 2], [0, 2], [2, 0], [2, 0]]
        result = evaluate(rows, [1, 1, 0, 1, 1, 0], target=1, threshold=0.5)
        self.assertEqual(result["correct"], 2)
        self.assertEqual((result["answered"], result["wrong"], result["missed"]), (3, 1, 2))
        self.assertEqual(result["positives"], 4)
        self.assertEqual(result["coverage"], 3 / 6)
        self.assertEqual(result["error_rate"], 1 / 3)
        self.assertEqual(result["miss_rate"], 2 / 4)
        self.assertEqual(evaluate([[0, 1, 2]], [1], target=1, threshold=0.2)["answered"], 1)

    def test_zero_denominators_and_threshold_endpoints(self):
        empty = evaluate([], [])
        for key in ("samples", "correct", "answered", "positives", "missed", "wrong"):
            self.assertEqual(empty[key], 0)
        for key in ("accuracy", "nll", "brier", "ece", "coverage", "error_rate", "miss_rate"):
            self.assertIsNone(empty[key])
        silent = evaluate([[0, 0]], [0], threshold=1)
        self.assertEqual((silent["answered"], silent["wrong"], silent["miss_rate"]), (0, 0, 1))
        self.assertIsNone(silent["error_rate"])
        negative = evaluate([[-1000, 0]], [1], threshold=0)
        self.assertEqual((negative["coverage"], negative["error_rate"]), (1, 1))
        self.assertEqual(negative["missed"], 0)
        self.assertIsNone(negative["miss_rate"])

    def test_underflow_and_tiny_losses(self):
        result = evaluate([[10000, -10000, 0]], [1], threshold=1)
        self.assertEqual((result["nll"], result["brier"], result["ece"]), (20000, 2, 1))
        self.assertEqual(result["wrong"], 1)
        tiny = evaluate([[50, 0]], [0])["nll"]
        self.assertAlmostEqual(tiny / math.exp(-50), 1)
        self.assertEqual(probabilities([1e308, 1e308, 0], 5e-324), [0.5, 0.5, 0.0])

    def test_extreme_finite_logits_and_unrepresentable_loss(self):
        row = [1e308, -1e308]
        self.assertAlmostEqual(probabilities(row, 1e308)[0], 1 / (1 + math.exp(-2)))
        self.assertEqual(evaluate([row, row], [1, 0])["nll"], 1e308)
        with self.assertRaisesRegex(ValueError, "nll_overflow"):
            evaluate([row], [1])

    def test_fit_on_calibration_then_apply_to_separate_holdout(self):
        # Top class frequency 4/6 requires exp(gap / T) = 4 for three classes.
        gap = 2 * math.log(4)
        calibration = [[gap, 0, 0] for _ in range(6)]
        temperature = fit_temperature(calibration, [0, 0, 0, 0, 1, 2])
        self.assertAlmostEqual(temperature, 2, places=12)
        holdout = [[7, gap + 7, 7], [gap - 1, -1, -1], [3, 3, gap + 3]]
        labels = [1, 0, 1]
        raw = evaluate(holdout, labels, target=1)
        scaled = evaluate(holdout, labels, target=1, temperature=temperature)
        self.assertEqual((raw["correct"], scaled["correct"]), (2, 2))
        self.assertEqual((raw["answered"], scaled["answered"]), (1, 0))
        self.assertLess(scaled["nll"], raw["nll"])
        self.assertLess(scaled["brier"], raw["brier"])
        self.assertAlmostEqual(scaled["ece"], 0)
        self.assertEqual(evaluate(holdout, labels, target=1), raw)

    def test_one_temperature_for_unequal_margins(self):
        # At T=3 the two groups' inverse-temperature gradients cancel:
        # 3 * (2/3) * gap + 5 * (4/5 - 1) * (2 * gap) = 0.
        gap = 3 * math.log(2)
        rows = [[gap, 0]] * 3 + [[0, 2 * gap]] * 5
        self.assertAlmostEqual(fit_temperature(rows, [1] * 8), 3, places=12)

    def test_sharpening_and_scale_equivariance(self):
        for scale in (1e-120, 1.0, 1e120):
            with self.subTest(scale=scale):
                gap = scale * math.log(3) / 2
                rows = ((gap, 0), (0, gap), (gap, 0), (0, gap))
                temperature = fit_temperature(rows, (0, 1, 0, 0))
                self.assertAlmostEqual(temperature / scale, 0.5, places=12)

    def test_flat_separable_and_reversed_predictions(self):
        self.assertEqual(fit_temperature([[2, 2], [-3, -3]], [0, 1]), 1.0)
        for label in (0, 1):
            rows = [[2, 0], [0, 3]]
            labels = [label, 1 - label]
            temperature = fit_temperature(rows, labels)
            self.assertTrue(0 < temperature < math.inf)
            self.assertLess(evaluate(rows, labels, temperature=temperature)["nll"],
                            evaluate(rows, labels)["nll"])
        with self.assertRaises(ValueError):
            fit_temperature([], [])

    def test_reject_invalid_logits_and_batches(self):
        invalid = (None, [], [0], "12", [1, False], ["0", 0], [math.nan, 0],
                   [0, math.inf], [-math.inf, 0], [0, 10**400])
        for row in invalid:
            with self.subTest(row=row), self.assertRaises(ValueError):
                probabilities(row)
        for function in (fit_temperature, evaluate):
            batches = [(None, []), ([], None), ([], [0]), ([[0, 1]], []),
                       ([[0, 1], [1, 2, 3]], [0, 1])]
            batches.extend(([[0, 1]], [y]) for y in (-1, 2, False, 1.0, "1", None))
            batches.extend(([row], [0]) for row in invalid)
            for rows, labels in batches:
                with self.subTest(api=function.__name__, rows=rows, labels=labels):
                    with self.assertRaises(ValueError):
                        function(rows, labels)

    def test_reject_invalid_options(self):
        for value in (0, -1, True, math.inf, math.nan, "1", None):
            with self.subTest(temperature=value), self.assertRaises(ValueError):
                probabilities([0, 1], value)
            with self.assertRaises(ValueError):
                evaluate([[0, 1]], [0], temperature=value)
        for target in (-1, 2, False, 1.0, None):
            with self.subTest(target=target), self.assertRaises(ValueError):
                evaluate([[0, 1]], [0], target=target)
        for threshold in (-0.1, 1.1, False, math.inf, math.nan, "0.8", None):
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                evaluate([[0, 1]], [0], threshold=threshold)
