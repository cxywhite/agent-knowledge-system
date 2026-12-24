"""In-memory interface checks only. These fixtures do not measure ranking quality."""
import unittest

from agent_knowledge.search.reading_order import merge_rankings, reading_order


A, B, C, D, E = [(name, "v1") for name in "abcde"]
SCOPE = frozenset({A, B, C, D, E})
OLD = ("a", "v0")


class ReadingOrder(unittest.TestCase):
    def test_original_and_empty(self):
        self.assertEqual(reading_order([], allowed=set()), [])
        for mode in ("original", "support", "useful"):
            self.assertEqual(reading_order((B, A, B), allowed=SCOPE, mode=mode), [B, A])

    def test_stable_independent_scores_and_missing(self):
        refs = [D, C, A, B, C, E]
        scores = {C: (0, 1), A: (0.5, None), B: (0.5, 0), E: (None, 1)}
        before = refs.copy(), scores.copy()
        expected = {"original": [D, C, A, B, E], "support": [A, B, C, D, E],
                    "useful": [C, E, B, D, A]}
        for mode, order in expected.items():
            self.assertEqual(reading_order(refs, allowed=SCOPE, scores=scores, mode=mode), order)
        self.assertEqual((refs, scores), before)

    def test_scope_and_revision(self):
        for refs, scope in [([B], {A}), ([OLD], SCOPE), ([A, OLD], SCOPE),
                            ([A], {A, OLD}), ([A], [A])]:
            with self.subTest(refs=refs, scope=scope), self.assertRaises(ValueError):
                reading_order(refs, allowed=scope)
        for ref in (B, OLD, ("other", "v1"), ("", "v1")):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                reading_order([A], allowed=SCOPE, scores={ref: (1, 1)})

    def test_invalid_inputs(self):
        for refs in ({A}, ["a"], [["a", "v1"]], [(" a", "v1")], [("a", "")], [(1, "v1")]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                reading_order(refs, allowed=SCOPE)
        for options in (dict(mode="both"), dict(scores=[]), dict(scores={A: (1,)}),
                        dict(scores={A: [0, 1]}), dict(scores={A: (0, 1, 0)})):
            with self.subTest(options=options), self.assertRaises(ValueError):
                reading_order([A], allowed=SCOPE, **options)

    def test_validate_unused_scores_too(self):
        for bad in (False, True, "1", -0.01, 1.01, float("nan"), float("inf"), -float("inf")):
            for mode, pair in [("original", (bad, None)), ("support", (0, bad))]:
                with self.subTest(pair=pair, mode=mode), self.assertRaises(ValueError):
                    reading_order([A], allowed=SCOPE, scores={A: pair}, mode=mode)

    def test_limit(self):
        refs = [(str(i), "v1") for i in range(513)]
        scope = set(refs)
        self.assertEqual(reading_order(refs[:512], allowed=scope), refs[:512])
        with self.assertRaises(ValueError):
            reading_order(refs, allowed=scope)
        with self.assertRaises(ValueError):
            merge_rankings(refs[:256], refs[256:], allowed=scope)

    def test_merge_before_scoring(self):
        lexical, vector = [A, A, C], [B, C]
        merged = merge_rankings(lexical, vector, allowed=SCOPE)
        self.assertEqual(merged, [C, B, A])
        self.assertEqual(merge_rankings(lexical, vector, allowed=SCOPE, kind="exact"), [C, A, B])
        self.assertEqual(reading_order(merged, allowed=SCOPE, scores={A: (None, 0)},
                                       mode="useful"), [A, C, B])

    def test_merge_checks_both_channels(self):
        for lexical, vector in [([A], [B]), ([B], [A]), ([A], [OLD])]:
            with self.subTest(lexical=lexical, vector=vector), self.assertRaises(ValueError):
                merge_rankings(lexical, vector, allowed={A})
        with self.assertRaises(ValueError):
            merge_rankings([], [], allowed=set(), kind="unknown")
