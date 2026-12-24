"""检查合成盲测题的分组、覆盖和可能泄露标签的表面特征。"""

import json
import re
import unittest
from collections import Counter, defaultdict
from itertools import pairwise, permutations
from pathlib import Path


CASES = Path(__file__).resolve().parents[1] / "examples" / "decision-cases.json"
FIELDS = {"group", "split", "premise", "claim", "label", "kind"}
LABELS = {"entailment", "neutral", "contradiction"}
DOCUMENTS = {"calibration": 8, "test": 16}
COMMON_KINDS = {
    "caption", "causal", "hardware", "joint", "scheduling", "table", "transfer", "version",
}
EXTRA_KINDS = {
    "condition", "conflict", "negation", "number", "object", "relevance", "research", "time",
}


class DecisionCasesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads(CASES.read_text(encoding="utf-8"))
        cls.groups = defaultdict(list)
        for case in cls.cases:
            cls.groups[case["group"]].append(case)

    def test_schema_and_text(self):
        self.assertIsInstance(self.cases, list)
        for number, case in enumerate(self.cases, 1):
            with self.subTest(row=number):
                self.assertEqual(set(case), FIELDS)
                self.assertRegex(case["group"], r"^[a-z]+[0-9]{2}\Z")
                self.assertIn(case["split"], DOCUMENTS)
                for field in ("premise", "claim"):
                    text = case[field]
                    self.assertLessEqual(len(text), 120)
                    self.assertRegex(text, r"[\u4e00-\u9fff]")
                    self.assertRegex(text, r"^[\u4e00-\u9fff0-9，、。]+。\Z")
                self.assertNotIn(case["claim"][:-1], case["premise"])

    def test_one_triplet_per_document(self):
        for group, rows in self.groups.items():
            with self.subTest(group=group):
                self.assertCountEqual([r["label"] for r in rows], LABELS)
                self.assertEqual(len({r["premise"] for r in rows}), 1)
                self.assertEqual(len({r["split"] for r in rows}), 1)
        self.assertEqual(len({r["claim"] for r in self.cases}), len(self.cases))
        self.assertEqual(len({r["premise"] for r in self.cases}), len(self.groups))

    def test_split_sizes_and_project_isolation(self):
        projects = defaultdict(set)
        counts = Counter()
        for group, rows in self.groups.items():
            # 英文前缀标识项目，末两位是项目内的文档编号。
            split = rows[0]["split"]
            projects[split].add(group[:-2])
            counts[split] += 1
        self.assertEqual(counts, DOCUMENTS)
        self.assertTrue(projects["calibration"].isdisjoint(projects["test"]))

    def test_label_order(self):
        for split in DOCUMENTS:
            orders = [
                tuple(r["label"] for r in rows)
                for rows in self.groups.values() if rows[0]["split"] == split
            ]
            self.assertEqual(set(orders), set(permutations(LABELS)))
            for position in zip(*orders, strict=True):
                counts = Counter(position).values()
                self.assertLessEqual(max(counts) - min(counts), 1)

    def test_kind_coverage_and_balance(self):
        for split in DOCUMENTS:
            kinds = COMMON_KINDS if split == "calibration" else COMMON_KINDS | EXTRA_KINDS
            pairs = Counter(
                (r["kind"], r["label"]) for r in self.cases if r["split"] == split
            )
            self.assertEqual(pairs, {(k, label): 1 for k in kinds for label in LABELS})

    def test_wording_variety(self):
        for split in DOCUMENTS:
            rows = [r for r in self.cases if r["split"] == split]
            for label in LABELS:
                claims = [r["claim"] for r in rows if r["label"] == label]
                negated = {bool(re.search(r"[不没未无]", claim)) for claim in claims}
                self.assertEqual(negated, {False, True}, (split, label))

            # 用相邻两字的重合情况检查无关题与高重合的缺证据题是否同时保留。
            overlap = set()
            for row in rows:
                if row["label"] == "neutral":
                    claim_pairs = set(pairwise(row["claim"][:-1]))
                    overlap.add(not claim_pairs.isdisjoint(pairwise(row["premise"])))
            self.assertEqual(overlap, {False, True}, split)


if __name__ == "__main__":
    unittest.main()
