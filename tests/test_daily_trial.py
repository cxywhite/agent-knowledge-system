"""Isolated Windows reader contract checks. No installed program or user store."""
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from agent_knowledge.cli.daily_trial import main
from agent_knowledge.records.service import Service
from agent_knowledge.storage.safeio import canonical, inventory, new_root
from agent_knowledge.storage.store import Store
from tests.records.test_service import fixture, request


class DailyTrial(unittest.TestCase):
    def setUp(self):
        self.root = fixture()
        self.store = Store.create(self.root)
        self.cards = new_root(fixture())
        service = Service(self.store)
        service.submit(dict(request(body="A100 with 16 KiB"), operation="submit"))
        other = request(change="second", body="separate")
        other["meta"]["title"] = "读取目录 latency"
        service.submit(dict(other, operation="submit"))

    def call(self, *args, data=None, role="reader", expected=0):
        with patch("sys.stdin") as stdin, patch("sys.stdout") as stdout:
            stdin.buffer.read.return_value = canonical(data)
            code = main(self.root if role == "reader" else self.cards, role, list(args), "v2")
            raw = stdout.buffer.write.call_args.args[0]
        self.assertEqual(code, expected, raw[:90])
        self.assertLessEqual(len(raw), 4096)
        return json.loads(raw)

    def test_trial_does_not_log(self):
        before = inventory(self.root)
        self.assertEqual(self.call("version")["role"], "reader")
        found = self.call(data={"q": "读取目录"})
        self.assertEqual(found["release"], "v2")
        a, b = found["matches"]
        args = (a["id"], a["revision"])
        focus = self.call("focus", *args, data={"q": "读取目录", "need": ["A10", "KiB", "latency"]})
        self.assertEqual(focus["literal_offsets"], [None, 13, None])
        self.assertEqual(focus["next_title_hint"]["id"], b["id"])
        self.assertNotIn("body", focus)
        self.assertEqual(self.call("read", *args)["body"], "A100 with 16 KiB")
        self.assertEqual(inventory(self.root), before)
        self.assertFalse(inventory(self.cards))

    def test_no_root_override_or_mutation(self):
        before = inventory(self.root)
        for args in [["feedback"], ["submit"], ["revise"], ["status"], ["--root", "other"]]:
            self.call(*args, expected=2)
        hit = self.call(data={"q": "读取目录"})["matches"][0]
        data = {"q": "读取目录", "need": ["A100"]}
        self.call("focus", hit["id"], "a" * 64, data=data, expected=2)
        for extra in ({"need": []}, {"need": ["x"]*2}, {"root": "unknown"}):
            self.call("focus", hit["id"], hit["revision"], data=dict(data, **extra), expected=2)
        self.assertEqual(before, inventory(self.root))

    def test_feedback_is_explicit_and_idempotent(self):
        trial = self.call(data={"q": "读取目录"})["trial_id"]
        card = dict(trial_id=trial, client="codex", mode="focus", model=None,
                    rating=3, issue="miss", suggest="alias", outcome="partial")
        for _ in range(2):
            self.assertEqual(self.call("record", role="feedback", data=card)["state"], "recorded")
        self.assertEqual(self.call("record", role="feedback", data=dict(card, rating=4),
                                   expected=2)["state"], "conflict")
        for extra in ({"note": "unsolicited"}, {"model": "private text"}, {"trial_id": "../x"},
                      {"rating": True}, {"mode": "submit"}, {"issue": "private"}):
            self.call("record", role="feedback", data={**card, "trial_id": str(uuid4()), **extra},
                      expected=2)
        self.assertEqual(self.call("summary", role="feedback")["responses"], 1)
        self.assertEqual(len(inventory(self.cards)), 1)
