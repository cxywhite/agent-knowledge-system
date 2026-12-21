"""Synthetic, in-memory regressions; no fixture files and no cleanup.

Run from the implementation root:
    python -B -m unittest discover -s tests -p test_search_assess.py -v
"""

from copy import deepcopy
import hashlib
import itertools
import json
import unittest
from unittest.mock import patch
import uuid

from agent_knowledge.search.assess import RULE_VERSION, assess, validate_response
from agent_knowledge.storage.safeio import KBError
from agent_knowledge.search.index import INDEX_VERSION, build_segment, merge_segments, query_segments


def entry(label="sample", revision="one", body="Synthetic observation.", **metadata):
    meta = {
        "title": "Observation", "summary": "Retained synthetic example",
        "kind": "experience", "topic_id": "operations/storage", "project_ids": ["demo"],
        "tags": [], "question_aliases": [], "aliases": [], "platforms": [],
        "preconditions": [{"field": "platform", "op": "eq", "value": "windows"}],
        "excluded_conditions": [], "verification": "observed", "lifecycle": "active",
        "evidence_refs": [{"id": "e1", "source_id": "observation-1",
                           "summary": "Synthetic observation", "required": False}],
        "related_ids": [], "replacement_ids": [],
    }
    meta.update(metadata)
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "synthetic-search-assess/" + label)),
        "revision": hashlib.sha256((label + "/" + revision).encode()).hexdigest(),
        "body": body, "meta": meta,
        "scope": {"space": "personal", "visibility": "private", "project": "demo"},
        "parent_revisions": [], "author": "synthetic-owner",
    }


def keys(entries):
    return {(item["id"], item["revision"]) for item in entries}


class SearchTests(unittest.TestCase):
    def test_body_outside_preferred_topic_and_project_is_found(self):
        nearby = entry("nearby", topic_id="operations/storage", body="Storage mount notes.")
        other = entry("other", topic_id="biology/microscopy", project_ids=["other"],
                      body="# Lab notebook\nOrdinary text.\n## 结果\n显微镜出现焦点漂移。")
        other["scope"]["project"] = "other"
        segments = [build_segment([nearby]), build_segment([other])]
        hits = query_segments(segments, "焦点漂移", keys([nearby, other]), project="demo")
        self.assertEqual([hit["id"] for hit in hits], [other["id"]])
        self.assertEqual(hits[0]["section"], "结果")
        self.assertIn("焦点漂移", hits[0]["snippet"])
        self.assertEqual(hits[0]["match_status"], "found")
        self.assertEqual(query_segments(segments, "焦点漂移", keys([nearby, other]),
                                        project="demo", only_project=True), [])

    def test_stale_and_forbidden_results_filtered_before_top_k(self):
        stale = [entry("same", str(n), title="E_BUSY", body="E_BUSY " * 20) for n in range(12)]
        forbidden = [entry("private-" + str(n), title="E_BUSY") for n in range(12)]
        current = entry("same", "current", body="Only the current body records E_BUSY.")
        others = [entry("valid-" + str(n), body="E_BUSY was observed.") for n in range(3)]
        segments = [build_segment(stale + forbidden), build_segment([current] + others)]
        allowed = keys([current] + others)
        hits = query_segments(segments, "E_BUSY", allowed, limit=3)
        self.assertEqual(len(hits), 3)
        self.assertTrue(keys(hits).issubset(allowed))
        self.assertEqual(query_segments(segments, stale[0]["id"], {next(iter(keys([current])))})[0]["revision"],
                         current["revision"])
        self.assertEqual(query_segments(segments, forbidden[0]["id"], allowed), [])

    def test_exact_ascii_error_tokens_do_not_match_prefixes(self):
        long = entry("long", body="E_ACCESS_DENIED, ERR-42, 0x80070005.")
        short = entry("short", body="E_ACCESS, ERR-4, 0x8007000.")
        segment = build_segment([short, long])
        for query, expected in [("e_access_denied", long), ("E_ACCESS", short),
                                ("ERR-42", long), ("0x80070005", long)]:
            with self.subTest(query=query):
                hits = query_segments([segment], query, keys([long, short]))
                self.assertEqual([hit["id"] for hit in hits], [expected["id"]])

    def test_chinese_short_and_mixed_query(self):
        item = entry(body="磁盘满时出现 E_DISK_FULL，重试前检查容量。")
        segment = build_segment([item])
        for query in ("磁盘", "满", "磁盘 E_DISK_FULL"):
            with self.subTest(query=query):
                self.assertEqual(query_segments([segment], query, keys([item]))[0]["match_status"], "found")
        self.assertEqual(query_segments([segment], "磁盘 E_OTHER", keys([item]))[0]["match_status"], "weak_match")

    def test_exact_id_title_alias_and_question_alias(self):
        item = entry(title="A very specific title", aliases=["legacy-42"],
                     question_aliases=["磁盘满了怎么办"], body="An unrelated body.")
        distractor = entry("distractor", body="A very specific title legacy-42 磁盘满了怎么办")
        segment = build_segment([distractor, item])
        for query in (item["id"], "A very specific title", "LEGACY-42", "磁盘满了怎么办"):
            with self.subTest(query=query):
                hits = query_segments([segment], query, keys([item, distractor]))
                self.assertEqual(hits[0]["id"], item["id"])
                self.assertEqual(hits[0]["match_status"], "found")

    def test_all_search_fields_are_indexed(self):
        for field, value in [("title", "fieldtoken"), ("summary", "fieldtoken"),
                             ("aliases", ["fieldtoken"]), ("question_aliases", ["fieldtoken"]),
                             ("tags", ["fieldtoken"])]:
            with self.subTest(field=field):
                item = entry(**{field: value})
                hit = query_segments([build_segment([item])], "fieldtoken", keys([item]))[0]
                self.assertIn("fieldtoken", hit["snippet"])

    def test_project_preference_is_soft_and_scope_project_is_respected(self):
        preferred = entry("preferred", body="sharedword", project_ids=[])
        other = entry("other", body="sharedword", project_ids=["other"])
        other["scope"]["project"] = "other"
        segments = [build_segment([other, preferred])]
        hits = query_segments(segments, "sharedword", keys([other, preferred]), project="demo")
        self.assertEqual([hit["id"] for hit in hits], [preferred["id"], other["id"]])
        hits = query_segments(segments, "sharedword", keys([other, preferred]), project="demo", only_project=True)
        self.assertEqual([hit["id"] for hit in hits], [preferred["id"]])

    def test_merge_preserves_revisions_coverage_and_ranking(self):
        old = entry("same", "old", body="磁盘 E_BUSY")
        current = entry("same", "new", body="磁盘 E_BUSY now")
        another = entry("another", body="磁盘 E_BUSY elsewhere")
        segments = [build_segment([old]), build_segment([another, current])]
        before = deepcopy(segments)
        merged = merge_segments(segments + [segments[0]])
        self.assertEqual(merged["revision_keys"], [list(key) for key in sorted(keys([old, current, another]))])
        self.assertEqual(len(merged["documents"]), 3)
        self.assertEqual(json.loads(json.dumps(merged, ensure_ascii=False)), merged)
        self.assertEqual(merged["index_version"], INDEX_VERSION)
        for allowed in (keys([old, current, another]), keys([current, another]), keys([old])):
            for query in ("磁盘", "E_BUSY", old["id"], "nonexistent"):
                with self.subTest(allowed=allowed, query=query):
                    self.assertEqual(query_segments(segments, query, allowed),
                                     query_segments([merged], query, allowed))
                    self.assertEqual(query_segments(segments + segments, query, allowed),
                                     query_segments(segments, query, allowed))
        self.assertEqual(segments, before)

    def test_same_revision_with_conflicting_content_is_rejected(self):
        first = entry()
        second = deepcopy(first)
        second["body"] = "Different immutable content"
        with self.assertRaises(KBError) as caught:
            merge_segments([build_segment([first]), build_segment([second])])
        self.assertEqual(caught.exception.code, "conflicting_index_revision")

    def test_order_is_deterministic_and_build_does_not_alias_inputs(self):
        items = [entry(str(n), body="identical queryword") for n in range(3)]
        original = deepcopy(items)
        expected = None
        for order in itertools.permutations(items):
            segment = build_segment(list(order))
            result = query_segments([segment], "queryword", keys(items))
            expected = result if expected is None else expected
            self.assertEqual(result, expected)
        self.assertEqual(items, original)
        segment["documents"][0]["sections"][0]["text"] = "changed only in output"
        self.assertEqual(items, original)

    def test_long_body_snippet_centers_on_match(self):
        item = entry(body="## Details\n" + "filler " * 100 + "E_FINAL " + "tail " * 100)
        hit = query_segments([build_segment([item])], "E_FINAL", keys([item]))[0]
        self.assertIn("E_FINAL", hit["snippet"])
        self.assertLessEqual(len(hit["snippet"]), 242)
        self.assertEqual(hit["section"], "Details")

    def test_fenced_code_does_not_create_a_markdown_section(self):
        item = entry(body="## Actual section\n```python\n# faux heading\nE_CODE\n```\n")
        hit = query_segments([build_segment([item])], "E_CODE", keys([item]))[0]
        self.assertEqual(hit["section"], "Actual section")

    def test_empty_queries_limits_and_index_versions(self):
        item = entry(body="needle")
        segment = build_segment([item])
        self.assertEqual(build_segment([])["revision_keys"], [])
        self.assertEqual(merge_segments([])["revision_keys"], [])
        for query in ("", "   ", "!?", "absentword"):
            self.assertEqual(query_segments([segment], query, keys([item])), [])
        self.assertEqual(query_segments([segment], "needle", set()), [])
        self.assertEqual(query_segments([segment], "needle", keys([item]), limit=0), [])
        for limit in (-1, True, 1.5):
            with self.assertRaises(KBError):
                query_segments([segment], "needle", keys([item]), limit=limit)
        with self.assertRaises(KBError):
            query_segments([segment], None, keys([item]))
        with self.assertRaises(KBError):
            query_segments([segment], "needle", keys([item]), only_project=True)
        incompatible = {**segment, "index_version": "unrecognized"}
        with self.assertRaises(KBError):
            query_segments([incompatible], "needle", keys([item]))
        with self.assertRaises(KBError):
            merge_segments([incompatible])


class AssessTests(unittest.TestCase):
    def test_known_violation_has_priority_over_unknown_rule_and_evidence(self):
        item = entry(verification="proposed", evidence_refs=[], preconditions=[
            {"field": "platform", "op": "eq", "value": "windows"},
            {"field": "driver", "op": "future_operator", "value": 7},
            {"field": "memory", "op": "gte", "value": 16},
        ])
        result = assess(item, {"platform": "linux"})
        self.assertEqual(result["state"], "inapplicable")
        self.assertEqual(result["violated"][0]["field"], "platform")
        self.assertTrue({"driver", "memory", "verification"}.issubset({row["field"] for row in result["missing"]}))
        self.assertTrue(validate_response(result))

    def test_truth_table_for_known_unknown_and_evidence(self):
        for platform, unknown, evidence in itertools.product(("windows", "linux", None), (False, True), (False, True)):
            with self.subTest(platform=platform, unknown=unknown, evidence=evidence):
                item = entry()
                if unknown:
                    item["meta"]["preconditions"].append({"field": "x", "op": "future", "value": 1})
                if not evidence:
                    item["meta"]["evidence_refs"] = []
                environment = {} if platform is None else {"platform": platform}
                result = assess(item, environment)
                expected = "inapplicable" if platform == "linux" else (
                    "unknown" if platform is None or unknown or not evidence else "applicable")
                self.assertEqual(result["state"], expected)
                self.assertIs(result["execution_authorized"], False)
                self.assertTrue(validate_response(result))

    def test_empty_and_missing_preconditions_never_imply_universal_applicability(self):
        for conditions in ([], None, "natural language condition"):
            with self.subTest(conditions=conditions):
                result = assess(entry(preconditions=conditions), {"platform": "windows"})
                self.assertEqual(result["state"], "unknown")
                self.assertIn("preconditions", [row["field"] for row in result["missing"]])
        item = entry()
        item["meta"] = {key: value for key, value in item["meta"].items() if key != "preconditions"}
        self.assertEqual(assess(item, {"platform": "windows"})["state"], "unknown")
        result = assess(entry(preconditions=[], platforms=["windows"]), {"platform": "linux"})
        self.assertEqual(result["state"], "inapplicable")

    def test_missing_environment_unknown_operator_and_version_are_unknown(self):
        for condition, environment in [
            ({"field": "memory", "op": "gte", "value": 8}, {}),
            ({"field": "memory", "op": "gte", "value": 8}, {"memory": None}),
            ({"field": "version", "op": "gte", "value": "2.9"}, {"version": "2.10"}),
            ({"field": "x", "op": "new_op", "value": 1}, {"x": 1}),
            ({"field": "x", "op": "in", "value": "abc"}, {"x": "a"}),
            ({"field": "x", "op": "eq"}, {"x": 1}),
        ]:
            with self.subTest(condition=condition):
                result = assess(entry(preconditions=[condition]), environment)
                self.assertEqual(result["state"], "unknown")
                self.assertTrue(result["missing"])
        self.assertEqual(assess(entry(component_versions={"engine": ">=2.0"}),
                                {"platform": "windows"})["state"], "unknown")

    def test_supported_predicate_truth_table_and_numeric_boundaries(self):
        for op, value, pass_value, fail_value in [
            ("eq", "windows", "windows", "linux"),
            ("ne", "linux", "windows", "linux"),
            ("in", ["windows", "linux"], "windows", "macos"),
            ("not_in", ["linux"], "windows", "linux"),
            ("gte", 8, 8, 7.9), ("lte", 8, 8.0, 8.1),
        ]:
            for actual, state in [(pass_value, "applicable"), (fail_value, "inapplicable")]:
                with self.subTest(op=op, actual=actual):
                    item = entry(preconditions=[{"field": "x", "op": op, "value": value}])
                    self.assertEqual(assess(item, {"x": actual})["state"], state)

    def test_boolean_is_not_number_and_ordering_rejects_nonfinite(self):
        item = entry(preconditions=[{"field": "x", "op": "eq", "value": 1}])
        self.assertEqual(assess(item, {"x": True})["state"], "inapplicable")
        item["meta"]["preconditions"][0]["op"] = "gte"
        for actual in (True, float("nan"), float("inf"), "2"):
            with self.subTest(actual=actual):
                self.assertEqual(assess(item, {"x": actual})["state"], "unknown")

    def test_nested_environment_field_and_exact_dotted_field(self):
        item = entry(preconditions=[{"field": "gpu.memory", "op": "gte", "value": 8}])
        self.assertEqual(assess(item, {"gpu": {"memory": 8}})["state"], "applicable")
        self.assertEqual(assess(item, {"gpu.memory": 4, "gpu": {"memory": 8}})["state"], "inapplicable")

    def test_excluded_condition_and_platform_scope(self):
        item = entry(excluded_conditions=[{"field": "mode", "op": "eq", "value": "production"}])
        for mode, state in [("production", "inapplicable"), ("test", "applicable"), (None, "unknown")]:
            with self.subTest(mode=mode):
                result = assess(item, {"platform": "windows", "mode": mode})
                self.assertEqual(result["state"], state)
        result = assess(entry(platforms=["linux"]), {"platform": "windows"})
        self.assertEqual(result["state"], "inapplicable")
        self.assertEqual(result["violated"][0]["condition_kind"], "platform")

    def test_control_lifecycle_overrides_same_body_revision(self):
        item = entry()
        initial = assess(item, {"platform": "windows"})
        for lifecycle in ("deprecated", "superseded"):
            with self.subTest(lifecycle=lifecycle):
                result = assess(item, {"platform": "windows"}, control={
                    "lifecycle": lifecycle, "disputes": [], "checkpoint": "new-control"})
                self.assertEqual(result["state"], "inapplicable")
                self.assertEqual(result["revision"], initial["revision"])
                self.assertEqual(result["lifecycle"], lifecycle)
                self.assertEqual(result["control_checkpoint"], "new-control")
                self.assertNotIn("recommendation", result["allowed_uses"])
        self.assertEqual(item["meta"]["lifecycle"], "active")
        self.assertEqual(assess(entry(lifecycle="unrecognized"), {"platform": "windows"})["state"], "unknown")

    def test_only_relevant_unresolved_disputes_block(self):
        for dispute, state in [
            ({"id": "d1", "status": "open"}, "inapplicable"),
            ({"id": "d1", "status": "resolved"}, "applicable"),
            ({"id": "d1", "relevant": False}, "applicable"),
            ({"id": "d1", "purposes": ["execute"]}, "applicable"),
            ("unresolved-reference", "inapplicable"),
        ]:
            with self.subTest(dispute=dispute):
                result = assess(entry(), {"platform": "windows"}, control={"disputes": [dispute]})
                self.assertEqual(result["state"], state)
                self.assertEqual(result["disputes"], [dispute])
        self.assertEqual(assess(entry(), {"platform": "windows"}, purpose="execute",
                                control={"disputes": [{"purposes": ["execute"]}]})["state"], "inapplicable")

    def test_independent_sources_are_not_counted_by_relay_or_summary(self):
        references = [
            {"id": "relay-a", "source_id": "same-source", "summary": "Same text"},
            {"id": "relay-b", "source_id": "same-source", "summary": "Same text"},
        ]
        item = entry(verification="reproduced", evidence_refs=references)
        result = assess(item, {"platform": "windows"})
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["evidence_scope"]["independent_count"], 1)
        self.assertEqual(len(result["evidence_scope"]["references"]), 2)
        item["meta"]["evidence_refs"][1]["source_id"] = "independent-source"
        result = assess(item, {"platform": "windows"})
        self.assertEqual(result["state"], "applicable")
        self.assertEqual(result["evidence_scope"]["independent_count"], 2)
        self.assertEqual(result["evidence_scope"]["references"][0]["summary"],
                         result["evidence_scope"]["references"][1]["summary"])

    def test_missing_required_evidence_blocks_but_optional_is_reported(self):
        item = entry()
        item["meta"]["evidence_refs"].append({"id": "attachment", "source_id": "s2", "summary": "Unavailable",
                                               "required": True, "available": False})
        result = assess(item, {"platform": "windows"})
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["evidence_scope"]["independent_count"], 1)
        item["meta"]["evidence_refs"][1]["required"] = False
        result = assess(item, {"platform": "windows"})
        self.assertEqual(result["state"], "applicable")
        self.assertIs(result["missing"][0]["required"], False)
        self.assertTrue(validate_response(result))

    def test_evidence_without_source_cannot_claim_independence(self):
        item = entry(evidence_refs=[{"id": "e1", "summary": "An observation", "required": True}])
        result = assess(item, {"platform": "windows"})
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["evidence_scope"]["independent_count"], 0)

    def test_proposed_and_unsupported_purpose_remain_unknown(self):
        self.assertEqual(assess(entry(verification="proposed"), {"platform": "windows"})["state"], "unknown")
        result = assess(entry(), {"platform": "windows"}, purpose="invented-purpose")
        self.assertEqual(result["state"], "unknown")
        self.assertIn("purpose", [row["field"] for row in result["missing"]])
        result = assess(entry(), {"platform": "linux"}, purpose="invented-purpose")
        self.assertEqual(result["state"], "inapplicable")
        for purpose in ("reference", "reuse", "recommend", "recommendation", "execute"):
            result = assess(entry(), {"platform": "windows"}, purpose=purpose)
            self.assertIs(result["execution_authorized"], False)
            self.assertNotIn("execute", result["allowed_uses"])

    def test_finding_and_learning_do_not_upgrade_observation(self):
        for kind, payload in [
            ("finding", {"observed": "Service recovered", "candidate_cause": "Cache", "causal_evidence": []}),
            ("learning_state", {"discussed": ["Fractions"], "self_report": "Not sure", "exercise_evidence": []}),
        ]:
            with self.subTest(kind=kind):
                item = entry(kind=kind, **{kind: payload})
                original = deepcopy(item)
                result = assess(item, {"platform": "windows"})
                self.assertEqual(item, original)
                self.assertEqual(result["evidence_scope"]["verification"], "observed")
                self.assertNotIn("mastery", result)
                self.assertNotIn("confirmed_cause", result)

    def test_result_is_detached_and_preserves_evidence_scope(self):
        item = entry(tested_scope=["single synthetic device"], verified_scope=["windows test"])
        control = {"checkpoint": {"sequence": 3}, "disputes": [{"id": "d1", "status": "resolved"}]}
        original, original_control = deepcopy(item), deepcopy(control)
        result = assess(item, {"platform": "windows"}, control=control)
        self.assertEqual(result["evidence_scope"]["tested_scope"], ["single synthetic device"])
        self.assertEqual(result["rule_version"], RULE_VERSION)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        result["evidence_scope"]["references"][0]["summary"] = "Changed result"
        result["disputes"][0]["status"] = "open"
        result["control_checkpoint"]["sequence"] = 4
        self.assertEqual(item, original)
        self.assertEqual(control, original_control)

    def test_contradictory_applicable_responses_are_rejected(self):
        good = assess(entry(), {"platform": "windows"})
        mutations = [
            {"violated": [{"field": "platform"}]},
            {"missing": [{"field": "driver", "required": True}]},
            {"missing": [{"field": "driver"}]},
            {"matched": []}, {"execution_authorized": True},
            {"lifecycle": "deprecated"}, {"disputes": [{"id": "open"}]},
            {"allowed_uses": ["execute"]}, {"purpose": "invented-purpose"},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                with self.assertRaises(KBError):
                    validate_response({**deepcopy(good), **mutation})
        tampered = deepcopy(good)
        tampered["evidence_scope"]["independent_count"] = 9
        with self.assertRaises(KBError):
            validate_response(tampered)
        tampered = deepcopy(good)
        tampered["evidence_scope"]["references"] = []
        with self.assertRaises(KBError):
            validate_response(tampered)

    def test_invalid_and_contradictory_unknown_responses_are_rejected(self):
        good = assess(entry(), {"platform": "windows"})
        for bad in (None, [], {}, {**good, "state": "maybe"}, {**good, "missing": None},
                    {**good, "state": "unknown"}, {**good, "state": "inapplicable"},
                    {**good, "rule_version": "unknown"}):
            with self.subTest(bad=bad):
                with self.assertRaises(KBError):
                    validate_response(bad)
        blocked = assess(entry(), {"platform": "linux"})
        blocked["state"] = "unknown"
        blocked["missing"] = [{"field": "driver", "required": True}]
        with self.assertRaises(KBError):
            validate_response(blocked)
        with self.assertRaises(KBError):
            assess(entry(), [])
        with self.assertRaises(KBError):
            assess(entry(), {}, control=[])

    def test_modules_execute_without_filesystem_calls(self):
        item = entry(body="磁盘 E_BUSY")
        with patch("builtins.open", side_effect=AssertionError("filesystem access")), \
                patch("io.open", side_effect=AssertionError("filesystem access")), \
                patch("os.open", side_effect=AssertionError("filesystem access")):
            segment = build_segment([item])
            merged = merge_segments([segment])
            self.assertEqual(query_segments([merged], "磁盘", keys([item]))[0]["id"], item["id"])
            self.assertEqual(assess(item, {"platform": "windows"})["state"], "applicable")


if __name__ == "__main__":
    unittest.main()
