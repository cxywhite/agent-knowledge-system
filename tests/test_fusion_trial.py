"""Synthetic retrieval cases. No store, model, or session is involved."""
import unittest

from agent_knowledge.search.fusion_trial import evaluate


A, X, B, C, D, E, M = [(name, "v1") for name in "AXBCDEM"]
LEXICAL = [A, X, B]
VECTOR = [C, D, E]
ALLOWED = frozenset(LEXICAL + VECTOR + [M])


class FusionTrialTests(unittest.TestCase):
    def test_vector_tie_break_and_two_different_misses(self):
        trial = evaluate(LEXICAL, VECTOR, allowed=ALLOWED, relevant={C, X, M})
        self.assertEqual(trial["union_size"], 6)
        self.assertEqual(trial["union_hits"], 2)
        self.assertEqual(trial["union_recall"], 2 / 3)
        self.assertEqual(trial["recall_misses"], 1)  # M never made either list.
        self.assertEqual(trial["rrf"], dict(top3=[C, A, D], hits=1, ranking_losses=1,
                                            gained=0, lost=0))  # D displaced X.
        self.assertEqual(trial["by_kind"], trial["rrf"])
        self.assertNotIn("reranked", trial)

    def test_exact_term_can_help_or_hurt_on_identical_lists(self):
        for labels, gained, lost in (({X}, 1, 0), ({D}, 0, 1), ({X, D}, 1, 1)):
            with self.subTest(labels=labels):
                trial = evaluate(LEXICAL, VECTOR, allowed=ALLOWED, relevant=labels, kind="exact")
                self.assertEqual(trial["rrf"]["top3"], [C, A, D])
                arm = trial["by_kind"]
                self.assertEqual(arm["top3"], [A, C, X])
                self.assertEqual((arm["gained"], arm["lost"]), (gained, lost))
                self.assertEqual(arm["ranking_losses"], lost)

    def test_model_reranks_whole_union_and_preserves_rrf_ties(self):
        scores = {A: 0, X: 2, B: 0, C: 0, D: -1, E: 3, M: 100}
        trial = evaluate(LEXICAL, VECTOR, allowed=ALLOWED, relevant={E, X, D, M},
                         model_scores=scores)
        self.assertEqual(trial["reranked"], dict(top3=[E, X, C], hits=2, ranking_losses=1,
                                                 gained=2, lost=1))
        self.assertEqual(trial["recall_misses"], 1)  # A score cannot retrieve M.

    def test_shared_candidate_gets_both_votes_but_duplicates_do_not_vote(self):
        trial = evaluate([A, A, X, B], [C, D, B], allowed=ALLOWED, relevant={B})
        # Two third-place votes at k=60 beat either first-place vote.
        self.assertEqual(trial["rrf"]["top3"], [B, C, A])
        self.assertEqual(trial["union_size"], 5)
        self.assertEqual(trial["rrf"]["hits"], 1)

    def test_denied_and_stale_rows_cannot_affect_positions_counts_or_scores(self):
        denied, stale = ("hidden", "v1"), ("M", "old")
        scores = dict.fromkeys(LEXICAL + VECTOR, 0)
        clean = evaluate(LEXICAL, VECTOR, allowed=ALLOWED, relevant={X}, model_scores=scores)
        for extra in (denied, stale):
            trial = evaluate(LEXICAL, [extra, *VECTOR], allowed=ALLOWED,
                             relevant={X, extra}, model_scores={**scores, extra: 9})
            self.assertEqual(trial, clean)
            self.assertEqual(trial["relevant_count"], 1)

    def test_empty_scope_has_no_candidates_or_recall_denominator(self):
        trial = evaluate([X], [D], allowed=set(), relevant={X}, model_scores={D: 10})
        self.assertIsNone(trial["union_recall"])
        self.assertEqual(trial["union_size"], 0)
        for name in ("rrf", "by_kind", "reranked"):
            self.assertEqual(trial[name]["top3"], [])

    def test_conflicting_revisions_and_self_asserted_access_are_rejected(self):
        old = ("X", "old")
        with self.assertRaisesRegex(ValueError, "multiple_revisions"):
            evaluate([X], [], allowed={X, old}, relevant={X})
        with self.assertRaisesRegex(ValueError, "multiple_revisions"):
            evaluate([X], [old], allowed=ALLOWED, relevant={X})
        with self.assertRaises(ValueError):
            evaluate([dict(id="X", revision="v1", allowed=True)], [], allowed=set(), relevant=set())
        with self.assertRaises(ValueError):
            evaluate([X], [], allowed={X: False}, relevant={X})

    def test_bad_or_missing_relevance_scores(self):
        for score in (float("nan"), float("inf"), -float("inf"), True, "1", {"allowed": True}):
            with self.subTest(score=score), self.assertRaisesRegex(ValueError, "invalid_score"):
                evaluate([X], [], allowed=ALLOWED, relevant={X}, model_scores={X: score})
        with self.assertRaisesRegex(ValueError, "missing_score"):
            evaluate([X], [D], allowed=ALLOWED, relevant={X}, model_scores={D: 1})
