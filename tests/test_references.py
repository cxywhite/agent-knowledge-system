"""Synthetic reference cards exercise the repository's real read and write paths."""
import json
import unittest
import uuid

from agent_knowledge.records import references as refs
from agent_knowledge.records.service import Service
from agent_knowledge.search.agent import run, selected
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.storage.store import Store
from tests.records.test_service import fixture


def uid():
    return str(uuid.uuid4())


class References(unittest.TestCase):
    def setUp(self):
        self.raw = ("Title\r\n" + '测"🙂' * 1400 + "\r\nOther\n").encode()
        self.options = dict(source=uid(), edition=uid(), scope="Proposal", topic="demo/notes",
                            sections=[dict(key="main", first=1, last=1, title="Queues",
                                           summary="Limits", aliases=["Queue limits"], tags=[]),
                                      dict(key="cost", first=2, last=2, title="Delivery",
                                           summary="Overlap", aliases=["Pending jobs"], tags=["backfill"])])
        self.rows, self.m = refs.prepare(self.raw, **self.options)
        self.ids = [r["id"] for r in self.rows]
        self.entries = [dict(id=k, state="saved", revision="a"*64) for k in self.ids]
        self.b = refs.bind(self.m, self.entries)
        self.msg = refs.request(self.m["source"], self.m["edition"], self.ids[1], uid())

    def test_batch_search_receipt_and_paging(self):
        service = Service(Store.create(fixture()))
        rows = [dict(r, change_id="single", operation="submit", candidate_revision="1") for r in self.rows]
        preview = service.submit_batch(rows, owner_import=True, preview=True)
        self.assertEqual(0, service.status()["entries_visible"])
        self.assertTrue(preview)
        receipt = service.submit_batch(rows, owner_import=True)
        self.assertEqual("local_only", receipt["sharing"])
        binding = refs.bind(self.m, receipt["entries"])
        self.assertEqual(1, sum(e["event"]["type"] == "index" for e in service.store.snapshot()["events"]))
        for i, query in enumerate(["Queue limits", "backfill"]):
            matches = json.loads(run(canonical(dict(q=query)), root=service.store.root))["matches"]
            self.assertEqual(self.ids[i], matches[0]["id"])
        offset, parts = 0, []
        while offset is not None:
            page = refs.read_page(binding, self.msg, allowed=lambda *a: True,
                                  current=lambda *a: selected(service, *a), load=lambda: self.raw, offset=offset)
            self.assertLessEqual(len(canonical(page))+1, 4096)
            parts.append(page["body"])
            offset = page["next_offset"]
        self.assertGreater(len(parts), 1)
        self.assertEqual(self.raw.decode().splitlines(keepends=True)[1], "".join(parts))
        service.submit(dict(rows[1], operation="revise", change_id="next", body="Changed",
                            base_revision=receipt["entries"][1]["revision"]))
        with self.assertRaisesRegex(KBError, "review_required"):
            refs.read_page(binding, self.msg, allowed=lambda *a: True,
                           current=lambda *a: selected(service, *a), load=self.fail)

    def test_local_only(self):
        self.assertEqual({"kind", "source", "edition", "card", "operation"}, set(self.msg))
        for data in [self.msg, self.rows]:
            self.assertNotIn(self.m["sha256"], canonical(data).decode())
            self.assertNotIn("first", canonical(data).decode())
        self.assertEqual(len(set(self.ids)), 2)
        updated, _ = refs.prepare(self.raw, **dict(self.options, edition=uid()))
        self.assertEqual(self.ids, [r["id"] for r in updated])

    def test_reject_before_source_read(self):
        for msg in [dict(self.msg, path="x"), dict(self.msg, edition=uid()), dict(self.msg, source=uid()),
                    dict(self.msg, card=uid()), dict(self.msg, operation="bad")]:
            with self.assertRaises(KBError):
                refs.read_page(self.b, msg, allowed=self.fail, current=self.fail, load=self.fail)
        with self.assertRaises(KBError):
            refs.read_page(self.b, self.msg, allowed=lambda *a: False, current=self.fail, load=self.fail)
        with self.assertRaises(KBError):
            refs.read_page(self.b, self.msg, allowed=lambda *a: True,
                           current=lambda *a: {"state": "review_required"}, load=self.fail)

    def test_change_and_limits(self):
        def current(card, rev):
            return dict(state="review", id=card, revision=rev, conditions=dict(kind="reference"), body="Overlap")
        for raw, offset in [(b"new", 0), (self.raw, -1), (self.raw, 50000), (self.raw, False)]:
            with self.assertRaises(KBError):
                refs.read_page(self.b, self.msg, allowed=lambda *a: True, current=current,
                               load=lambda: raw, offset=offset)

    def test_bad_plans(self):
        for attr in [dict(first=0), dict(last=4), dict(key="cost"), dict(title="Delivery"),
                     dict(summary="private/example"), dict(tags="bad")]:
            with self.assertRaises(KBError):
                a, b = self.options["sections"]
                refs.prepare(self.raw, **dict(self.options, sections=[dict(a, **attr), b]))
        for entries in [[], self.entries[:1]*2, [self.entries[0], dict(self.entries[1], state="disputed")]]:
            with self.assertRaises(KBError):
                refs.bind(self.m, entries)
