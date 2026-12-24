import json
import unittest

from agent_knowledge.search.caution import survey
from agent_knowledge.search.trace import unpack
from agent_knowledge.storage.safeio import KBError
from tests.fixtures import block_io


def card():
    return json.loads('''{"client":"codex","rating":4,"outcome":"used","issue":"ranking","suggest":"rerank","trace":{"schema":"trial-trace/1","event_id":"00000000-0000-4000-8000-000000000001","occurred_at":"2026-01-03T12:00:00Z","agent":"agent-abcdef01","client":"codex","model":"gpt-6","origin":{"node":"node-ea","container":"container-bb","project":"project-lab"},"run":{"node":"node-ws","container":null,"project":"project-work"},"valid_from":null,"valid_until":null,"strategy":"cautious"}}''')


class TraceTest(unittest.TestCase):
    def setUp(self):
        block_io(self)

    def test_legacy_and_traced_have_same_score(self):
        row = card()
        old = {k:v for k,v in row.items() if k != "trace"}
        self.assertEqual(unpack([old]), ([old], {}))
        rows, receipt = unpack([old, row])
        self.assertEqual(survey(rows), survey([old, old]))
        self.assertEqual(receipt["audit"]["untraced"], 1)
        for field in ("agent", "event_id", "model"):
            self.assertNotIn(row["trace"][field], str(receipt))
        self.assertEqual(receipt["audit"]["batch_digest"],
                         unpack([old, row])[1]["audit"]["batch_digest"])

    def test_unknown_model_and_no_ranking_input(self):
        item = {"request":{"q":"合成样例"}, "expected":None}
        trace = dict(card()["trace"], model=None)
        rows, receipt = unpack([dict(item, trace=trace)])
        self.assertEqual(rows, [item])
        self.assertEqual(receipt["audit"]["unknown_models"], 1)

    def test_identity_time_and_scope(self):
        row = card()
        for patch in [dict(agent="private"), dict(model="https://example.invalid"),
                      dict(client="dsh"), dict(user="other"),
                      dict(origin=dict(row["trace"]["origin"], node="10.0.0.1")),
                      dict(valid_from="2026-02-01T00:00:00Z", valid_until="2026-01-01T00:00:00Z"),
                      dict(occurred_at="2026-01-03"), dict(event_id="123")]:
            with self.subTest(fields=list(patch)), self.assertRaises(KBError):
                unpack([dict(row, trace=dict(row["trace"], **patch))])
        with self.assertRaises(KBError):
            unpack([row, row])
