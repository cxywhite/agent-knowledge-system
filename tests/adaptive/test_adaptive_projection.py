"""Independent numeric stage 5 oracles; no Store, files, network or processes.

The expected thresholds are literal examples from v2.2, not a reimplementation
of production arithmetic. Each test uses only detached synthetic input rows.
"""
from __future__ import annotations

import copy
from dataclasses import FrozenInstanceError, asdict, replace
import unittest

from agent_knowledge.adaptive.contract import ObservationSnapshot, rule, scope, snapshot
from agent_knowledge.adaptive.projection import project, quality, _combine
from agent_knowledge.storage.safeio import KBError
from tests.fixtures import (DEFAULT_RULE, QUALITY_FIELDS, baseline_rows, block_io,
                              corrected, evidence, observation, quality_case,
                              quality_cases, rows, scope_data, sha, uid, windows)


class AdaptiveProjectionTests(unittest.TestCase):
    def setUp(self):
        block_io(self)

    def project(self, items, *, baseline=None, rules=None, scope_value=None, start=1):
        value = observation(items, scope=scope_value)
        return project(snapshot(value), rule(rules), baseline, start_sequence=start)

    def assertDecision(self, value, decision, status, cost=None, fallback=None):
        self.assertEqual(decision, value["decision"])
        self.assertEqual(status, value["data_status"])
        self.assertEqual({"cost": cost, "fallback": fallback}, value["signals"])

    def test_rule_exact_defaults_and_all_calibration_edges(self):
        self.assertEqual(DEFAULT_RULE, rule())
        for field, accepted, refused in (
                ("cost_ratio_milli", (1300, 1500, 2000), (1299, 2001)),
                ("consecutive_windows", (2, 3), (1, 4)),
                ("cooldown_windows", (3, 6), (2, 7))):
            for value in accepted:
                with self.subTest(field=field, value=value):
                    source = dict(DEFAULT_RULE, **{field: value})
                    self.assertEqual(source, rule(source))
            for value in (*refused, True, False, 2.0, "2", None):
                with self.subTest(field=field, invalid=value), self.assertRaises(KBError):
                    rule(dict(DEFAULT_RULE, **{field: value}))
        for name in ("window_size", "min_complete", "quality_percent", "max_fee_units", "approved"):
            with self.subTest(extra=name), self.assertRaises(KBError):
                rule(dict(DEFAULT_RULE, **{name: 1}))
        for name in DEFAULT_RULE:
            with self.subTest(missing=name), self.assertRaises(KBError):
                rule({k: v for k, v in DEFAULT_RULE.items() if k != name})
        detached = rule()
        detached["cost_ratio_milli"] = 2000
        self.assertEqual(1500, rule()["cost_ratio_milli"])

    def test_snapshot_trusted_type_frozen_and_deeply_detached(self):
        source = observation(rows(2))
        with self.assertRaises(FrozenInstanceError):
            source.source_revision = "0" * 64
        with self.assertRaises(KBError):
            snapshot(asdict(source))
        class Pretender(ObservationSnapshot):
            pass
        with self.assertRaises(KBError):
            snapshot(Pretender(**asdict(source)))
        result = snapshot(source)
        result["rows"][0]["reading_cost"] = 99
        result["scope"]["task_type"] = "other"
        self.assertEqual(100, source.rows[0]["reading_cost"])
        self.assertEqual("diagnosis", source.scope["task_type"])
        for field in ("knowledge_generation", "control_checkpoint", "authorization_revision", "source_revision"):
            with self.subTest(field=field), self.assertRaises(KBError):
                snapshot(replace(source, **{field: "not-a-sha"}))

    def test_row_types_exact_schema_and_contiguous_unique_membership(self):
        source = rows(3)
        for field, value in (("sequence", True), ("sequence", 0), ("complete", 1),
                             ("reading_cost", True), ("reading_cost", -1), ("reading_cost", 1.0),
                             ("fallback", 1), ("feedback", "success"), ("task_id", "task"),
                             ("body", "task text"), ("path", "private-input")):
            bad = copy.deepcopy(source)
            bad[0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(KBError):
                snapshot(observation(bad))
        for field in source[0]:
            bad = copy.deepcopy(source)
            bad[0] = {k: v for k, v in bad[0].items() if k != field}
            with self.subTest(missing=field), self.assertRaises(KBError):
                snapshot(observation(bad))
        for field, value in (("sequence", 1), ("task_id", source[0]["task_id"]), ("sequence", 4)):
            bad = copy.deepcopy(source)
            bad[1][field] = value
            with self.subTest(duplicate_or_gap=field, value=value), self.assertRaises(KBError):
                snapshot(observation(bad))
        self.assertEqual(source, snapshot(observation(list(reversed(source))))["rows"])
        self.assertEqual(2000, len(snapshot(observation(rows(2000)))["rows"]))
        with self.assertRaises(KBError):
            snapshot(observation(rows(2001)))

    def test_completion_requires_metrics_but_never_requires_feedback(self):
        for feedback in ("absent", "not_used", "adopted", "unknown", "conflicted"):
            with self.subTest(feedback=feedback):
                value = self.project(rows(20, feedback=feedback))["windows"][0]
                self.assertEqual(20, value["complete_tasks"])
                self.assertTrue(value["qualified"])
                self.assertEqual(20, value["feedback_counts"][feedback])
        for field in ("reading_cost", "fallback"):
            incomplete = rows(1)
            incomplete[0][field] = None
            with self.subTest(missing=field), self.assertRaises(KBError):
                snapshot(observation(incomplete))
            incomplete[0]["complete"] = False
            self.assertFalse(snapshot(observation(incomplete))["rows"][0]["complete"])

    def test_23_registered_17_complete_plus_3_late_never_repartitions(self):
        initial = rows(20, complete=17, cost=100, fallback_count=5) + rows(3, start=21, cost=900)
        before = self.project(initial)
        first, tail = before["windows"]
        self.assertEqual((1, 20, 20, 17, 3), tuple(first[k] for k in
            ("start_sequence", "end_sequence", "registered_tasks", "complete_tasks", "missing_tasks")))
        self.assertTrue(first["closed"])
        self.assertFalse(first["qualified"])
        self.assertEqual(1700, first["reading_cost_total"])
        self.assertEqual(100, first["mean_reading_cost"])
        self.assertEqual(5 / 17, first["fallback_ratio"])
        self.assertEqual((21, 40, 3), (tail["start_sequence"], tail["end_sequence"], tail["registered_tasks"]))
        self.assertFalse(tail["closed"])
        self.assertFalse(tail["qualified"])
        repaired = copy.deepcopy(initial)
        for index in (17, 18, 19):
            repaired[index].update(complete=True, reading_cost=100, fallback=False)
        after = self.project(repaired)
        self.assertEqual(first["id"], after["windows"][0]["id"])
        self.assertNotEqual(first["revision"], after["windows"][0]["revision"])
        self.assertEqual(tail, after["windows"][1])
        self.assertEqual(20, after["windows"][0]["complete_tasks"])
        self.assertTrue(after["windows"][0]["qualified"])
        self.assertEqual(2000, after["windows"][0]["reading_cost_total"])
        self.assertEqual(0.25, after["windows"][0]["fallback_ratio"])

    def test_coverage_18_is_inclusive_and_missing_values_do_not_inflate_cost(self):
        for complete, eligible in ((17, False), (18, True), (19, True), (20, True)):
            with self.subTest(complete=complete):
                items = rows(20, complete=complete, cost=10, fallback_count=6)
                for item in items[complete:]:
                    item.update(reading_cost=1000000, fallback=True, feedback="adopted")
                window = self.project(items)["windows"][0]
                self.assertEqual(eligible, window["qualified"])
                self.assertEqual(complete * 10, window["reading_cost_total"])
                self.assertEqual(10, window["mean_reading_cost"])
                self.assertEqual(6, window["fallback_tasks"])
                self.assertEqual(6 / complete, window["fallback_ratio"])

    def test_first_three_qualified_windows_fixed_weighted_baseline(self):
        items = windows({"complete": 17}, {"complete": 18, "cost": 100, "fallback_count": 3},
                        {"complete": 20, "cost": 200, "fallback_count": 4},
                        {"complete": 19, "cost": 300, "fallback_count": 5})
        value = self.project(items)
        baseline = value["baseline"]
        self.assertEqual(57, baseline["complete_tasks"])
        self.assertEqual(11500, baseline["reading_cost_total"])
        self.assertEqual(12, baseline["fallback_tasks"])
        self.assertEqual([{k: w[k] for k in ("id", "revision")} for w in value["windows"][1:4]], baseline["windows"])
        extended = items + rows(40, start=81, cost=1000)
        later = self.project(extended, baseline=baseline)
        self.assertEqual(baseline, later["baseline"])
        self.assertFalse(later["baseline_changed"])
        self.assertDecision(later, "trigger", "complete", True, False)
        self.assertEqual(sha({k: v for k, v in baseline.items() if k != "digest"}), baseline["digest"])

    def test_no_baseline_or_one_comparison_window_is_insufficient(self):
        for count in (0, 19, 20, 40, 59, 60, 79, 80, 99):
            with self.subTest(count=count):
                items = baseline_rows()[:count]
                if count > 60:
                    items += rows(count - 60, start=61, cost=1000, fallback_count=count - 60)
                self.assertDecision(self.project(items), "insufficient_data", "insufficient")

    def test_all_nine_signal_combinations_match_fixed_v22_table(self):
        expected = [
            (True, True, "trigger", "complete"), (True, False, "trigger", "complete"),
            (False, True, "trigger", "complete"), (False, False, "no_trigger", "complete"),
            (True, None, "trigger", "partial"), (None, True, "trigger", "partial"),
            (False, None, "insufficient_data", "partial"), (None, False, "insufficient_data", "partial"),
            (None, None, "insufficient_data", "insufficient")]
        for cost, fallback, decision, status in expected:
            with self.subTest(cost=cost, fallback=fallback):
                self.assertEqual((decision, status), _combine(cost, fallback))

    def test_two_consecutive_windows_each_must_meet_signal(self):
        for cost, fallbacks, expected_cost, expected_fallback, decision in (
                (150, 6, True, True, "trigger"), (150, 5, True, False, "trigger"),
                (149, 6, False, True, "trigger"), (149, 5, False, False, "no_trigger")):
            with self.subTest(cost=cost, fallbacks=fallbacks):
                items = baseline_rows() + rows(20, start=61, cost=cost, fallback_count=fallbacks)
                items += rows(20, start=81, cost=cost, fallback_count=fallbacks)
                self.assertDecision(self.project(items), decision, "complete", expected_cost, expected_fallback)
        # Neither a transient spike nor alternating cost/fallback signals is a
        # repeated signal; summing the two windows would give the wrong answer.
        for a, b in (({"cost": 1000}, {"cost": 100}),
                     ({"cost": 150, "fallback_count": 4}, {"cost": 100, "fallback_count": 6})):
            items = baseline_rows() + rows(20, start=61, **a) + rows(20, start=81, **b)
            self.assertDecision(self.project(items), "no_trigger", "complete", False, False)

    def test_cost_threshold_uses_exact_products_not_rounded_means(self):
        for total, trigger in ((2999, False), (3000, True), (3001, True)):
            items = baseline_rows()
            for start in (61, 81):
                window = rows(20, start=start, cost=150, fallback_count=4)
                window[-1]["reading_cost"] += total - 3000
                items += window
            with self.subTest(total=total):
                self.assertDecision(self.project(items), "trigger" if trigger else "no_trigger",
                                    "complete", trigger, False)

    def test_fallback_requires_both_30_percent_and_ten_percentage_points(self):
        # 20% -> 30% is inclusive; 25% -> 30% fails the increase gate;
        # 0% -> 25% fails the absolute gate; 25% -> 35% passes both.
        for old, new, passed in ((4, 6, True), (5, 6, False), (0, 5, False), (5, 7, True)):
            with self.subTest(old=old, new=new):
                items = baseline_rows(fallback_count=old)
                items += rows(20, start=61, fallback_count=new) + rows(20, start=81, fallback_count=new)
                self.assertDecision(self.project(items), "trigger" if passed else "no_trigger", "complete", False, passed)

    def test_zero_cost_baseline_preserves_fallback_signal_and_unknown_reason(self):
        for fallbacks, decision, status, signal in ((6, "trigger", "partial", True),
                                                  (4, "insufficient_data", "partial", False)):
            items = baseline_rows(cost=0)
            items += rows(20, start=61, cost=999, fallback_count=fallbacks)
            items += rows(20, start=81, cost=999, fallback_count=fallbacks)
            value = self.project(items)
            self.assertDecision(value, decision, status, None, signal)
            self.assertIn("zero_cost_baseline", value["reason_codes"])

    def test_ineligible_window_breaks_run_and_open_tail_does_not(self):
        items = baseline_rows() + rows(20, start=61, cost=150)
        items += rows(20, start=81, cost=150, complete=17) + rows(20, start=101, cost=150)
        self.assertDecision(self.project(items), "insufficient_data", "insufficient")
        items += rows(20, start=121, cost=150)
        value = self.project(items)
        self.assertDecision(value, "trigger", "complete", True, False)
        tail = self.project(items + rows(19, start=141, cost=0, complete=0))
        self.assertDecision(tail, "trigger", "complete", True, False)
        self.assertEqual(value["windows"], tail["windows"][:-1])

    def test_three_window_calibration_and_start_sequence_keep_old_members_out(self):
        configured = dict(DEFAULT_RULE, consecutive_windows=3, cost_ratio_milli=1300)
        items = baseline_rows() + rows(40, start=61, cost=130)
        self.assertDecision(self.project(items, rules=configured), "insufficient_data", "insufficient")
        items += rows(20, start=101, cost=130)
        self.assertDecision(self.project(items, rules=configured), "trigger", "complete", True, False)
        # Rule changes at sequence 24; pre-switch tasks 1..23 are never used to
        # pad the first post-switch 20-member window.
        switched = rows(23, cost=9999) + rows(60, start=24, cost=100)
        switched += rows(60, start=84, cost=130)
        result = self.project(switched, rules=configured, start=24)
        self.assertEqual([24, 44, 64, 84, 104, 124], [w["start_sequence"] for w in result["windows"]])
        self.assertEqual(6000, result["baseline"]["reading_cost_total"])
        self.assertDecision(result, "trigger", "complete", True, False)
        for start in (0, True, 145):
            with self.subTest(start=start), self.assertRaises(KBError):
                self.project(switched, rules=configured, start=start)

    def test_scope_dimensions_never_share_window_ids_or_baselines(self):
        base = self.project(baseline_rows())
        variations = [{"node_id": uid(50)}, {"knowledge_space": uid(51)}, {"category_id": uid(52)},
                      {"category_revision": "f" * 64}, {"project_id": uid(53)}, {"project_id": None},
                      {"task_type": "planning"}, {"model_binding": "synthetic-model-b"},
                      {"measurement_version": "characters-v2"},
                      {"cost_unit": "tokens", "measurement_version": "tokenizer-v1"},
                      {"data_kind": "real_observation"}]
        ids = {base["scope_id"]}
        for changes in variations:
            with self.subTest(scope=changes):
                alternate = scope_data(**changes)
                value = self.project(baseline_rows(), scope_value=alternate)
                self.assertEqual(sha(alternate), value["scope_id"])
                self.assertNotIn(value["scope_id"], ids)
                ids.add(value["scope_id"])
                self.assertFalse({w["id"] for w in value["windows"]} & {w["id"] for w in base["windows"]})
                pinned = self.project(baseline_rows(), scope_value=alternate, baseline=base["baseline"])
                self.assertTrue(pinned["baseline_changed"])
                self.assertDecision(pinned, "insufficient_data", "insufficient")
                self.assertEqual(base["baseline"], pinned["baseline"])

    def test_scope_exact_fields_and_tokens_cannot_be_disguised_characters(self):
        for bad in (dict(scope_data(), body="untrusted task text"),
                    scope_data(project_id=True), scope_data(category_revision="latest"),
                    scope_data(node_id="node"), scope_data(task_type="private/path"),
                    scope_data(data_kind="mixed"), scope_data(cost_unit="bytes")):
            with self.subTest(scope=bad), self.assertRaises(KBError):
                scope(bad)
        for version in ("characters-v1", "chars-v2", "unknown", "estimated", "tokens", ""):
            with self.subTest(version=version), self.assertRaises(KBError):
                scope(scope_data(cost_unit="tokens", measurement_version=version))
        accepted = scope_data(cost_unit="tokens", measurement_version="tokenizer-v1")
        self.assertEqual(accepted, scope(accepted))

    def test_late_baseline_correction_never_silently_replaces_pinned_revision(self):
        source = observation(baseline_rows() + rows(40, start=61, cost=150))
        original = project(snapshot(source), rule())
        changed = corrected(source, 0, reading_cost=101)
        result = project(snapshot(changed), rule(), original["baseline"])
        self.assertEqual(original["baseline"], result["baseline"])
        self.assertTrue(result["baseline_changed"])
        self.assertIn("baseline_changed", result["reason_codes"])
        self.assertDecision(result, "insufficient_data", "insufficient")
        self.assertEqual(original["windows"][0]["id"], result["windows"][0]["id"])
        self.assertNotEqual(original["windows"][0]["revision"], result["windows"][0]["revision"])
        # Repairing an earlier ineligible window after baseline registration
        # must not replace the already selected three qualified windows.
        items = rows(20, complete=17) + rows(60, start=21)
        pinned = self.project(items)["baseline"]
        for index in (17, 18, 19):
            items[index].update(complete=True, reading_cost=100, fallback=False)
        self.assertEqual(pinned, self.project(items, baseline=pinned)["baseline"])

    def test_current_evidence_correction_changes_input_and_window_not_baseline(self):
        source = observation(baseline_rows() + rows(40, start=61, cost=150))
        original = project(snapshot(source), rule())
        changed = corrected(source, 99, reading_cost=149)
        result = project(snapshot(changed), rule(), original["baseline"])
        self.assertFalse(result["baseline_changed"])
        self.assertEqual(original["baseline"], result["baseline"])
        self.assertNotEqual(original["input_digest"], result["input_digest"])
        self.assertNotEqual(original["windows"][-1]["revision"], result["windows"][-1]["revision"])
        self.assertDecision(result, "no_trigger", "complete", False, False)

    def test_determinism_checkpoints_rule_digest_and_output_detachment(self):
        source = observation(baseline_rows() + rows(40, start=61, cost=150))
        plain = snapshot(source)
        preserved = copy.deepcopy(plain)
        result = project(plain, rule())
        self.assertEqual(sha(DEFAULT_RULE), result["rule_revision"])
        unordered = replace(source, rows=tuple(reversed(source.rows)))
        self.assertEqual(result, project(snapshot(unordered), rule()))
        for field in ("source_revision", "control_checkpoint", "authorization_revision", "knowledge_generation"):
            with self.subTest(checkpoint=field):
                revised = project(snapshot(replace(source, **{field: "0" * 64})), rule(), result["baseline"])
                self.assertNotEqual(result["input_digest"], revised["input_digest"])
                self.assertEqual(result["windows"], revised["windows"])
                self.assertEqual(result["baseline"], revised["baseline"])
        new_rule = self.project(list(source.rows), rules=dict(DEFAULT_RULE, cooldown_windows=4), baseline=result["baseline"])
        self.assertTrue(new_rule["baseline_changed"])
        self.assertNotEqual(result["rule_revision"], new_rule["rule_revision"])
        result["baseline"]["windows"][0]["id"] = "0" * 64
        result["windows"][0]["feedback_counts"]["absent"] = 1000
        self.assertEqual(preserved, plain)
        self.assertEqual(20, project(plain, rule())["windows"][0]["feedback_counts"]["absent"])

    def test_quality_exact_15_percent_cost_boundary_and_no_fallback_regression(self):
        cases = quality_cases()
        good = quality(evidence(cases))
        self.assertTrue(good["passed"])
        self.assertEqual(2000, good["metrics"]["before_cost_total"])
        self.assertEqual(1700, good["metrics"]["after_cost_total"])
        self.assertEqual(0.15, good["metrics"]["cost_improvement_ratio"])
        cases[-1]["after_cost"] = 86  # 14.95%, never round this up to 15%.
        self.assertFalse(quality(evidence(cases))["passed"])
        cases[-1]["after_cost"] = 85
        cases[-1]["after_fallback"] = True
        self.assertFalse(quality(evidence(cases))["passed"])

    def test_quality_exact_15_percent_fallback_boundary_and_no_cost_regression(self):
        cases = quality_cases(after_cost=100, before_fallback=True, after_fallback=True)
        for item in cases[:3]:
            item["after_fallback"] = False
        good = quality(evidence(cases))
        self.assertTrue(good["passed"])
        self.assertEqual(20, good["metrics"]["before_fallback_tasks"])
        self.assertEqual(17, good["metrics"]["after_fallback_tasks"])
        cases[2]["after_fallback"] = True  # Only 10% improvement.
        self.assertFalse(quality(evidence(cases))["passed"])
        cases[2]["after_fallback"] = False
        cases[-1]["after_cost"] = 101
        self.assertFalse(quality(evidence(cases))["passed"])

    def test_quality_each_holdout_rare_exception_and_preservation_flag_required(self):
        original = quality_cases(3)
        for role in ("holdout", "rare", "exception"):
            with self.subTest(missing=role):
                cases = [item for item in original if item["role"] != role]
                self.assertFalse(quality(evidence(cases))["passed"])
            for field in QUALITY_FIELDS:
                with self.subTest(role=role, failed=field):
                    cases = copy.deepcopy(original)
                    next(item for item in cases if item["role"] == role)[field] = False
                    for statistical in (True, False):
                        self.assertFalse(quality(evidence(cases), statistical=statistical)["passed"])
        tuning_only = [quality_case(i, role="tuning", after_cost=0) for i in range(3)]
        self.assertFalse(quality(evidence(tuning_only))["passed"])

    def test_quality_zero_baselines_and_case_based_mode_do_not_claim_improvement(self):
        cases = quality_cases(3, before_cost=0, after_cost=0)
        result = quality(evidence(cases))
        self.assertFalse(result["passed"])
        self.assertIsNone(result["metrics"]["cost_improvement_ratio"])
        self.assertIsNone(result["metrics"]["fallback_improvement_ratio"])
        self.assertTrue(quality(evidence(cases), statistical=False)["passed"])
        cases = quality_cases(before_cost=0, after_cost=0, before_fallback=True, after_fallback=True)
        for case in cases[:3]:
            case["after_fallback"] = False
        self.assertTrue(quality(evidence(cases))["passed"])
        cases[-1]["after_cost"] = 1
        self.assertFalse(quality(evidence(cases))["passed"])

    def test_quality_fixed_dataset_and_exact_types_reject_replacement_or_payload(self):
        cases = quality_cases(3)
        value = evidence(cases)
        shuffled = dict(value, cases=list(reversed(value["cases"])))
        self.assertEqual(quality(value), quality(shuffled))
        for field, modified in (("before_cost", 99), ("before_fallback", True),
                                 ("role", "tuning"), ("case_id", uid(8888))):
            changed = copy.deepcopy(value)
            changed["cases"][0][field] = modified
            with self.subTest(pinned_field=field), self.assertRaises(KBError):
                quality(changed)
        after_only = copy.deepcopy(value)
        after_only["cases"][0]["after_cost"] = 84
        self.assertTrue(quality(after_only)["passed"])
        for field, modified in (("before_cost", True), ("after_cost", -1), ("after_cost", 85.0),
                                 ("before_fallback", 1), ("reachable", "true"),
                                 ("body", "task text"), ("approved", True)):
            changed = copy.deepcopy(value)
            changed["cases"][0][field] = modified
            with self.subTest(field=field), self.assertRaises(KBError):
                quality(changed)
        duplicate = copy.deepcopy(value)
        duplicate["cases"].append(copy.deepcopy(duplicate["cases"][0]))
        with self.assertRaises(KBError):
            quality(duplicate)
        with self.assertRaises(KBError):
            quality(value, statistical=1)
        self.assertEqual(value, evidence(cases))


if __name__ == "__main__":
    unittest.main()
