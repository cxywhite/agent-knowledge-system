from dataclasses import replace
import unittest

from agent_knowledge.records.table_evidence import TableLayout, fingerprint, observations
from agent_knowledge.search.decision import Evidence, Question, Prediction, decide
from agent_knowledge.search.supplement import supplement


class TableChecks(unittest.TestCase):
    def setUp(self):
        self.item = Evidence("doc", "edition", "table", "median\nSystem\n20\n25\nA\n45\n50\nB\n–\n43")
        self.layout = TableLayout(fingerprint(self.item), 1, ("System", "20", "25"),
                                  ("A", "B"), "max", "K", (("stat", "median"),), ("20", "25"))
        self.rows = observations(self.item, self.layout)

    def verify(self, subject="A", stat="median", col="25", value="50", unit="K", item=None):
        return decide(Question("test"), [item or self.item], subject=subject, requirements={"max": value},
                      conditions=dict(stat=stat, column=col, unit=unit), observations=self.rows,
                      index_complete=True, current=lambda: "v1", predict=lambda *_: Prediction(1, 0, 0, 1))

    def test_exact_column_and_scope(self):
        self.assertEqual("supported", self.verify()["action"])
        self.assertEqual("refuted", self.verify(col="20")["action"])
        for kwargs in (dict(stat="P99"), dict(unit="M"), dict(subject="C"), dict(col="30")):
            self.assertEqual("need_evidence", self.verify(**kwargs)["action"])

    def test_dash_is_not_zero(self):
        self.assertEqual("need_evidence", self.verify(subject="B", col="20", value="0")["action"])

    def test_old_projections_cannot_follow_a_revision(self):
        for item in (replace(self.item, revision="v2"), replace(self.item, text="new text")):
            with self.assertRaisesRegex(ValueError, "stale_table"):
                observations(item, self.layout)
            with self.assertRaisesRegex(ValueError, "stale_observation"):
                self.verify(item=item)

    def test_column_order_and_invalid_projection(self):
        for kwargs in (dict(columns=("System",)), dict(headings=("System", "25", "20")),
                       dict(rows=("B", "A")), dict(scope=(("unit", "K"),)), dict(caption_lines=2)):
            with self.assertRaises(ValueError):
                observations(self.item, replace(self.layout, **kwargs))
        changed = replace(self.item, text=self.item.text.replace("50", "fifty"))
        with self.assertRaisesRegex(ValueError, "invalid_cell"):
            observations(changed, replace(self.layout, stamp=fingerprint(changed)))


class RecallChecks(unittest.TestCase):
    def setUp(self):
        a, b, c, d = self.refs = [(s, "v1") for s in "abcd"]
        self.args = dict(query="缓存预热与延迟", lexical=[a, b, c], vector=[b, c, d], shown=[a, b, c],
                         allowed=set(self.refs), titles={a: "延迟", b: "时间", c: "缓存", d: "缓存预热"},
                         action="need_evidence")

    def test_no_read_for_conflict_or_answer(self):
        for action in ("supported", "refuted", "none", "review", "conflict"):
            self.assertEqual([], supplement(**dict(self.args, action=action)))

    def test_only_new_information(self):
        self.assertEqual(self.refs[3:], supplement(**self.args))
        self.assertEqual([], supplement(**dict(self.args, query="延迟")))
        self.assertEqual([], supplement(**dict(self.args, allowed=set(self.refs[:3]))))
        with self.assertRaisesRegex(ValueError, "refresh_required"):
            supplement(**dict(self.args, allowed=set(self.refs[1:])))
