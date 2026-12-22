"""Owner workflows against fresh synthetic stores only. Preserve every fixture."""
import copy
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from agent_knowledge.cli.main import main
from agent_knowledge.records.batch import parse_lines
from agent_knowledge.records.service import Service, Context
from agent_knowledge.search.agent import run
from agent_knowledge.storage.safeio import canonical, inventory, KBError
from agent_knowledge.storage.store import Store
from tests.fixtures import block_io
from tests.records.test_service import fixture, request


def row(n, body=None):
    return dict(body=body or f"sample-{n}", meta=dict(
        title=f"Fixture {n}", summary="reading trial", verification="observed",
        evidence_refs=[dict(id=f"ref-{n}", source_id="synthetic", summary="observation")]))


class OwnerWorkflows(unittest.TestCase):
    def setUp(self):
        block_io(self, filesystem=False)
        self.root = fixture()
        self.store = Store.create(self.root)
        self.service = Service(self.store)

    def cli(self, *args, raw=b"", expected=0):
        output = io.BytesIO()
        with patch("sys.stdin") as stdin, patch("sys.stdout") as stdout:
            stdin.buffer = io.BytesIO(raw)
            stdout.buffer = output
            code = main(["--root", str(self.root), *args])
        self.assertEqual(code, expected, output.getvalue()[:120])
        return json.loads(output.getvalue())

    def save(self, n, body="demo", **meta):
        sample = row(n, body)
        sample["meta"].update(meta)
        ack = self.cli("submit", raw=canonical(dict(sample, change_id=str(n), candidate_revision="1")))
        entry, = ack["result"]["entries"]
        self.key = entry["id"], entry["revision"]
        return ack["result"]["reading"][0]

    def page(self, kind, value):
        raw = run(b"", self.key, root=self.root, page=(kind, value))
        self.assertLessEqual(len(raw), 4096)
        return json.loads(raw)

    def test_access_failure_diagnosed_without_unlocking(self):
        self.save(0)
        before = inventory(self.root)
        original = Path.open

        def deny(path, mode="r", *args, **kwargs):
            if path == self.root / "writer.lock" and any(x in mode for x in "+wax"):
                raise PermissionError("sensitive fixture")
            return original(path, mode, *args, **kwargs)

        with patch.object(Path, "open", deny):
            for cmd in ["status", "diagnose"]:
                self.assertEqual(self.cli(cmd, expected=2)["error"], "lock_access_denied")
            for args in [("lookup",), ("selected", *self.key), ("evidence", *self.key, "1")]:
                out = self.cli(*args, raw=canonical(dict(q="Fixture")), expected=2)
                self.assertEqual(out, dict(state="lock_access_denied"))
            self.assertEqual(self.cli("lookup", raw=b"[]", expected=2)["state"], "invalid_query")
        self.assertEqual(self.cli("diagnose")["result"]["lock"], "acquired")
        self.assertEqual(before, inventory(self.root))

    def test_busy_distinct_from_denied(self):
        target = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        with patch(target, side_effect=BlockingIOError()), patch(
                "agent_knowledge.storage.store.time.monotonic", side_effect=[1, 12]):
            self.assertEqual(self.cli("diagnose", expected=2)["error"], "writer_busy")

    def test_budget_at_and_above_limit(self):
        self.save(0, "a")
        full = run(b"", self.key, root=self.root)
        for limit in (4096, 4097):
            info = self.save(limit % 10, "x" * (limit + 1 - len(full)))
            data = run(b"", self.key, root=self.root)
            self.assertEqual(info["required_bytes"], limit)
            self.assertEqual(info["excess_bytes"], limit - 4096)
            self.assertLessEqual(len(data), 4096)
            if limit == 4096:
                self.assertEqual(len(data), limit)
                self.assertEqual(json.loads(data)["state"], "review")
            else:
                self.assertEqual(json.loads(data)["mode"], "selected-page")

    def test_utf8_escape_and_condition_roundtrip(self):
        self.assertEqual(self.save(0, "x"*1400)["mode"], "selected")
        self.assertEqual(self.save(1, "测"*1400)["mode"], "selected-page")
        body = '测"\\\n🙂' * 740
        info = self.save(2, body, platforms=["demo"])
        blocked = self.cli("selected", *self.key, expected=2)
        self.assertEqual(blocked["required_bytes"], info["required_bytes"])
        self.assertEqual(blocked["state"], "budget_blocked")
        offset, parts = 0, []
        while offset is not None:
            item = self.page("selected-page", offset)
            self.assertFalse(item["complete"])
            self.assertEqual(item["offset"], offset)
            self.assertEqual(item["conditions"]["platforms"], ["demo"])
            parts.append(item["body"])
            self.assertTrue(parts[-1])
            offset = item["next_offset"]
        self.assertEqual("".join(parts), body)
        self.assertEqual(self.page("selected-page", len(body))["state"], "invalid_page")

    def test_conditions_cannot_be_dropped_to_fit(self):
        info = self.save(0, "text", tested_scope="测"*2000)
        self.assertEqual(info["mode"], "owner-read")
        self.assertEqual(self.page("selected-page", 0), {"state": "conditions_too_large"})

    def test_evidence_allowlist_paging_and_empty(self):
        self.save(0, verification="proposed", evidence_refs=[])
        self.assertEqual(self.page("evidence", 1)["evidence"], [])
        self.assertFalse(self.cli("selected", *self.key)["evidence_available"])
        self.save(1)
        self.assertEqual(self.cli("selected", *self.key)["evidence_count"], 1)
        self.assertFalse(self.cli("selected", *self.key)["evidence_available"])
        self.assertEqual(self.page("evidence", 1)["evidence"], [])
        item = dict(row(1)["meta"]["evidence_refs"][0], agent_visible=True)
        self.save(3, evidence_refs=[item])
        self.assertTrue(self.cli("selected", *self.key)["evidence_available"])
        self.assertEqual(self.page("evidence", 1)["evidence"][0]["summary"], "observation")
        self.save(2, evidence_refs=[dict(item, sha256="a"*64, internal="never-return"),
                  dict(item, id="two", summary="测"*750),
                  dict(item, id="hidden", agent_visible=False),
                  dict(item, id="restricted", visibility="private"),
                  dict(item, id="bad", summary="https://example.invalid/"),
                  dict(item, id="missing", available=False)])
        first = self.cli("evidence", *self.key, "1")
        self.assertEqual(first["evidence_count"], 2)
        self.assertNotIn("never-return", str(first))
        self.assertEqual(first["evidence"][0]["sha256"], "a"*64)
        parts = [self.page("evidence", i)["evidence"][0]["summary"] for i in (2, 3)]
        self.assertEqual("".join(parts), "测"*750)
        self.assertEqual(self.page("evidence", 4)["state"], "invalid_page")

    def test_pages_recheck_access_and_head(self):
        self.save(1, "x"*6000)
        self.service.submit(request("rev", "new", operation="revise", id=self.key[0],
                                    base_revision=self.key[1]))
        for kind, n in [("evidence", 1), ("selected-page", 0)]:
            self.assertEqual(self.page(kind, n)["state"], "review_required")
        self.save(2)
        self.service.maintenance_control(self.key[0], dict(lifecycle="active", disputes=["flag"]))
        self.assertEqual(self.page("evidence", 1)["state"], "review_required")
        self.assertEqual(self.page("selected-page", 0)["state"], "review_required")
        profiles = copy.deepcopy(self.store.initial_policy["profiles"])
        profiles["owner"]["projects"] = ["another"]
        self.service.maintenance_policy(profiles)
        self.assertEqual(self.page("evidence", 1)["state"], "unavailable")
        self.assertEqual(self.page("selected-page", 0)["state"], "unavailable")

    def test_preview_atomic_commit_and_original_id(self):
        raw = b"\n".join(canonical(row(i, "测"*1400 if i==1 else None)) for i in range(14))
        cmd = ("import-jsonl", "--change-id", "batch")
        before = inventory(self.root)
        plan = self.cli(*cmd, raw=raw)["result"]
        self.assertEqual(plan["reading"][1]["mode"], "selected-page")
        self.assertEqual(inventory(self.root), before)
        ack = self.cli(*cmd, "--apply", raw=raw)["result"]
        self.assertEqual(len(ack["entries"]), 14)
        self.assertTrue(ack["searchable_generation"])
        self.assertEqual(self.cli("status", "--change-id", "batch")["result"]["entries"], ack["entries"])
        after = inventory(self.root)
        self.assertEqual(self.cli(*cmd, "--apply", raw=raw)["result"]["entries"], ack["entries"])
        err = self.cli(*cmd, "--apply", raw=canonical(row(42)), expected=2)
        self.assertEqual(err["error"], "idempotency_conflict")
        self.assertEqual(after, inventory(self.root))
        another = self.cli("import-jsonl", "--change-id", "different", "--apply", raw=raw, expected=2)
        self.assertEqual(another["error"], "existing_record")
        self.assertEqual(after, inventory(self.root))
        events = self.store.snapshot()["events"]
        self.assertEqual(sum(r["event"]["type"]=="index" for r in events), 1)
        for i, ent in enumerate(ack["entries"]):
            actual, = self.service.read(ent["id"], ent["revision"])["entries"]
            self.assertEqual(actual["body"], "测"*1400 if i==1 else f"sample-{i}")

    def test_bad_line_never_commits_prefix(self):
        before = inventory(self.root)
        bad = row(2)
        bad["meta"]["evidence_refs"] = []
        for tail in (b"oops", b'{"meta":{},"meta":{}}', canonical(row(1)),
                     canonical(bad), canonical(dict(row(3), requested_share=True))):
            out = self.cli("import-jsonl", "--change-id", "bad", "--apply",
                           raw=canonical(row(1))+b"\n"+tail, expected=2)
            self.assertEqual(out["detail"], "line 2")
        self.assertEqual(before, inventory(self.root))

    def test_hidden_evidence_and_missing_required(self):
        item = row(5)
        ref = item["meta"]["evidence_refs"][0]
        ref.update(required=True, available=False)
        out = self.cli("import-jsonl", "--change-id", "missing", raw=canonical(item), expected=2)
        self.assertEqual(out["error"], "missing_evidence")
        ref.update(required=False, available=True, agent_visible=True, summary="synthetic@example.invalid")
        self.save(1, evidence_refs=[ref])
        self.assertEqual(self.page("evidence", 1)["evidence"], [])

    def test_lost_receipt_and_nonowner(self):
        rows = parse_lines(io.BytesIO(canonical(row(0))), "lost", "1")
        with self.assertRaises(KBError):
            Service(self.store, Context("other")).submit_batch(rows, owner_import=True)
        broken = Service(Store(self.root, fault=lambda stage: "lost" if stage == "ack" else None))
        with self.assertRaises(KBError) as exc:
            broken.submit_batch(rows, owner_import=True, with_budget=True)
        self.assertEqual(exc.exception.code, "execution_unknown")
        result = self.service.status("lost")
        self.assertEqual(len(result["entries"]), 1)
        self.assertIsNone(result["searchable_generation"])
        self.assertEqual(self.service.status()["entries_visible"], 1)
