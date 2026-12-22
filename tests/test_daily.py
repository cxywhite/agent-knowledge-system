"""Daily launch protocol on new, retained synthetic stores only."""
import io
import json
import unittest
from unittest.mock import patch

from agent_knowledge.cli.daily import main
from agent_knowledge.records.service import Service
from agent_knowledge.storage.safeio import canonical, check_local, inventory
from agent_knowledge.storage.store import Store
from tests.fixtures import block_io
from tests.records.test_service import EVIDENCE, fixture, request


class DailyTests(unittest.TestCase):
    def setUp(self):
        block_io(self, filesystem=False)
        check_local(EVIDENCE, must_exist=False)
        self.root = fixture()
        self.store = Store.create(self.root)

    def call(self, role, *args, raw=b"", expected=0, root=None):
        output = io.BytesIO()
        with patch("sys.stdin") as stdin, patch("sys.stdout") as stdout, patch("sys.stderr") as stderr:
            stdin.buffer, stdout.buffer = io.BytesIO(raw), output
            code = main(root or self.root, role, list(args))
            stderr.write.assert_not_called()
            stdout.write.assert_not_called()
        wire = output.getvalue()
        self.assertIs(type(code), int)
        self.assertEqual(code, expected, wire[:120])
        self.assertTrue(wire.endswith(b"\n"))
        self.assertNotIn(b"hidden_marker", wire)
        result = json.loads(wire)
        if role == "reader":
            self.assertLessEqual(len(wire), 4096)
            return result
        self.assertIs(result["ok"], expected == 0)
        return result if expected else result["result"]

    def test_legacy_lookup_read_and_receipts(self):
        payload = request()
        old = Service(self.store).submit(dict(payload, operation="submit"))
        before = inventory(self.root)
        hit, = self.call("reader", raw=canonical({"q": "读取目录", "must": ["目录"]}))["matches"]
        self.assertNotIn("body", hit)
        key = hit["id"], hit["revision"]
        selected = self.call("reader", "read", *key)
        self.assertTrue(selected["reference_only"])
        self.assertEqual(selected["body"], payload["body"])
        self.assertEqual(self.call("reader", "evidence", *key, "1")["evidence"], [])
        self.assertEqual(self.call("owner", "status", "submit", "c1", "1"), old)
        self.assertEqual(self.call("owner", "submit", raw=canonical(payload)), old)
        self.assertEqual(self.call("owner", "diagnose")["lock"], "acquired")
        self.assertEqual(inventory(self.root), before)

        edit = request("edit", "新正文", id=key[0], base_revision=key[1], candidate_revision="r2")
        ack = self.call("owner", "revise", raw=canonical(edit))
        self.assertEqual(self.call("owner", "status", "revise", "edit", "r2"), ack)
        self.assertEqual(self.call("owner", "status", "submit", "edit", "r2")["state"], "not_acknowledged")
        self.assertEqual(self.call("reader", "evidence", *key, "1", expected=2)["state"], "review_required")
        current = ack["entries"][0]["revision"]
        self.assertEqual(self.call("reader", "read", key[0], current)["body"], edit["body"])

    def test_long_body_keeps_conditions_and_rechecks_lifecycle(self):
        payload = request(body='测"\\\n🙂' * 740)
        payload["meta"]["excluded_conditions"] = [{"field": "mode", "op": "eq", "value": "dry"}]
        ack = self.call("owner", "submit", raw=canonical(payload))
        key = ack["entries"][0]["id"], ack["entries"][0]["revision"]
        blocked = self.call("reader", "read", *key, expected=2)
        self.assertEqual(blocked["state"], "budget_blocked")
        self.assertEqual(blocked["mode"], "selected-page")
        self.assertEqual(blocked["required_bytes"], ack["reading"][0]["required_bytes"])
        self.assertNotIn("body", blocked)
        offset, parts = 0, []
        while offset is not None:
            page = self.call("reader", "selected-page", *key, str(offset))
            self.assertEqual((page["id"], page["revision"], page["offset"]), (*key, offset))
            self.assertEqual(page["total_chars"], len(payload["body"]))
            for field in ("preconditions", "excluded_conditions"):
                self.assertEqual(page["conditions"][field], payload["meta"][field])
            self.assertTrue(page["body"])
            parts.append(page["body"])
            end = offset + len(page["body"])
            offset = page["next_offset"]
            self.assertEqual(offset, end if end < page["total_chars"] else None)
        self.assertEqual("".join(parts), payload["body"])
        Service(self.store).maintenance_control(key[0], {"lifecycle": "deprecated"})
        stale = self.call("reader", "selected-page", *key, str(len(parts[0])), expected=2)
        self.assertEqual(stale["state"], "review_required")
        self.assertNotIn("body", stale)
        wide = request("wide", "short")
        wide["meta"]["tested_scope"] = "测" * 2000
        item, = self.call("owner", "submit", raw=canonical(wide))["entries"]
        denied = self.call("reader", "selected-page", item["id"], item["revision"], "0", expected=2)
        self.assertEqual(denied, {"state": "conditions_too_large"})

    def test_private_and_unmarked_evidence_stay_hidden(self):
        payload = request()
        ref = payload["meta"]["evidence_refs"][0]
        ref["summary"] = "hidden_marker"
        payload["meta"]["evidence_refs"] += [
            dict(ref, id="two", private=True, agent_visible=True),
            dict(ref, id="three", visibility="private", agent_visible=True),
            dict(ref, id="four", summary="公开" * 350, agent_visible=True)]
        entry, = self.call("owner", "submit", raw=canonical(payload))["entries"]
        key = entry["id"], entry["revision"]
        self.assertEqual(self.call("reader", "read", *key)["evidence_pageable"], 1)
        first = self.call("reader", "evidence", *key, "1")
        last = self.call("reader", "evidence", *key, str(first["next_page"]))
        self.assertIsNone(last["next_page"])
        self.assertEqual(first["evidence_count"], 1)
        self.assertEqual("".join(p["evidence"][0]["summary"] for p in (first, last)), "公开" * 350)

    def test_batch_preview_atomicity_and_original_number(self):
        rows = [canonical({"body": body, "meta": request()["meta"]}) for body in ("first", "长" * 1500)]
        raw = b"\n".join(rows)
        cmd = "import-jsonl", "--change-id", "batch"
        before = inventory(self.root)
        self.assertEqual(self.call("owner", *cmd, raw=raw)["candidate_revision"], "1")
        cmd += "--candidate-revision", "3"
        plan = self.call("owner", *cmd, raw=raw)
        self.assertEqual(plan["state"], "preview")
        self.assertEqual(plan["reading"][1]["mode"], "selected-page")
        bad = self.call("owner", *cmd, "--apply", raw=rows[0] + b"\n" + rows[0], expected=2)
        self.assertEqual((bad["error"], bad["detail"]), ("duplicate_record", "line 2"))
        self.assertEqual(inventory(self.root), before)
        ack = self.call("owner", *cmd, "--apply", raw=raw)
        self.assertEqual(len(ack["entries"]), 2)
        after = inventory(self.root)
        self.assertEqual(self.call("owner", "status", "submit", "batch", "3"), ack)
        self.assertEqual(self.call("owner", *cmd, "--apply", raw=raw), ack)
        conflict = self.call("owner", *cmd, "--apply", raw=rows[0], expected=2)
        self.assertEqual(conflict["error"], "idempotency_conflict")
        self.assertEqual(inventory(self.root), after)

    def test_lost_batch_ack_reconcile_before_index(self):
        self.store.fault = lambda stage: "lost" if stage == "ack" else None
        row = canonical({"body": "sample", "meta": request()["meta"]})
        with patch("agent_knowledge.cli.main.Store", return_value=self.store):
            error = self.call("owner", "import-jsonl", "--change-id", "lost", "--apply", raw=row, expected=2)
        self.assertEqual(error["error"], "execution_unknown")
        before = inventory(self.root)
        status = "status", "submit", "lost", "1"
        ack = self.call("owner", *status)
        self.assertIsNone(ack["searchable_generation"])
        self.assertEqual(ack, self.call("owner", *status))
        self.assertEqual(inventory(self.root), before)
        self.assertTrue(self.call("owner", "index")["searchable_generation"])
        self.assertEqual(self.call("owner", "status")["entries_visible"], 1)
        self.assertEqual(self.call("owner", *status)["local_ack"], ack["local_ack"])

    def test_exact_commands_and_no_path_or_initialization(self):
        before = inventory(self.root)
        missing = fixture()
        path = str(missing / "hidden_marker")
        batch = ("import-jsonl", "--change-id", "batch")
        row = canonical({"body": "sample", "meta": request()["meta"]})
        for args in [("submit",), ("revise",), ("status",), ("diagnose",), ("index",),
                     (*batch, "--apply"), ("--root", path), ("init",), ("--help",)]:
            with self.subTest(role="reader", args=args), patch("pathlib.Path.open") as opened:
                self.call("reader", *args, raw=row if args[0] == "import-jsonl" else canonical(request()), expected=2)
                opened.assert_not_called()
        for args in [(), ("init",), ("read",), ("--help",), ("--root", path, "status"),
                     ("status", "migrate", "c", "1"), ("status", "submit", "", "1"),
                     ("status", "revise", "c", path), ("submit", "--input", path),
                     ("import-jsonl", "--change", "c"), (*batch, "--candidate-rev", "2"),
                     (*batch, "--input", path), (*batch, "--app"), (*batch, "--apply", "--apply"),
                     (*batch, "--change-id", "other"), (*batch, "--candidate-revision", "--apply")]:
            with self.subTest(role="owner", args=args), patch("pathlib.Path.open") as opened:
                self.call("owner", *args, raw=row if args[:1] == ("import-jsonl",) else canonical(request()), expected=2)
                opened.assert_not_called()
        self.call("other", "submit", raw=canonical(request()), expected=2)
        with patch.object(Store, "create") as create:
            self.call("owner", "init", root=missing, expected=2)
            create.assert_not_called()
        self.call("owner", "diagnose", root=missing, expected=2)
        self.call("owner", "submit", root=missing, raw=canonical(request()), expected=2)
        self.assertFalse(missing.exists())
        self.assertEqual(inventory(self.root), before)

    def test_strict_keys_cursors_and_stdin(self):
        entry, revision = "abcdef01-2345-6789-abcd-ef0123456789", "a" * 64
        for key in [(entry.upper(), revision), ("alias", revision), (entry, revision.upper()), (entry, "a")]:
            self.assertEqual(self.call("reader", "read", *key, expected=2)["state"], "invalid_query")
        for cmd in ("selected-page", "evidence"):
            for cursor in ("+1", " 1", "1_0", "-1", "01", "１", "9" * 5000):
                denied = self.call("reader", cmd, entry, revision, cursor, expected=2)
                self.assertEqual(denied["state"], "invalid_page")
        denied = self.call("reader", "evidence", entry, revision, "0", expected=2)
        self.assertEqual(denied["state"], "invalid_page")
        for raw in (b'{"q":"test","root":"hidden_marker"}', b'{"q":"a","q":"b"}', b'{"q":"a"}' + b" " * 2048):
            self.assertEqual(self.call("reader", raw=raw, expected=2)["state"], "invalid_query")
        before = inventory(self.root)
        data = request()
        data["meta"]["required_extensions"] = ["hidden_marker.v1"]
        error = self.call("owner", "submit", raw=canonical(data), expected=2)
        self.assertEqual(error["error"], "unsupported_extension")
        for raw in (canonical(request(root="hidden_marker")), canonical(request(operation="migrate")),
                    canonical(request(base_revision="")), b'{"body":0,"body":1}', b"x" * (2 * 1024 * 1024 + 1)):
            self.call("owner", "submit", raw=raw, expected=2)
        self.assertEqual(inventory(self.root), before)
