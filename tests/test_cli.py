"""Fresh interpreters and an unrelated working directory, using synthetic records only."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

from agent_knowledge.storage.safeio import check_local, inventory, new_root

BASE = Path(__file__).resolve().parents[1]


class Startup(unittest.TestCase):
    def setUp(self):
        local = check_local(BASE / ".local", must_exist=False)
        local.mkdir(exist_ok=True)
        self.cwd = new_root(local / ("cli-" + uuid4().hex))
        self.root = self.cwd / "demo"

    def cli(self, *args, data=b"", expected=0):
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-B", str(BASE / "kb.py"),
             "--root", str(self.root), *args],
            input=data, cwd=self.cwd, capture_output=True, timeout=45, check=False)
        self.assertEqual(result.returncode, expected, result.stderr[:300])
        return json.loads(result.stdout)

    def test_restart(self):
        self.assertFalse(self.cli("capabilities")["result"]["network"])
        self.assertFalse(self.root.exists())
        self.assertEqual(self.cli("init")["result"]["state"], "initialized")
        payload = (BASE / "examples/record.json").read_bytes()
        self.assertTrue(self.cli("submit", data=payload)["ok"])
        before = inventory(self.root)
        self.assertTrue(self.cli("submit", data=payload)["ok"])
        self.assertEqual(self.cli("status")["result"]["entries_visible"], 1)
        result = self.cli("lookup", data=(BASE / "examples/query.json").read_bytes())
        self.assertEqual(result["state"], "review")
        hit, = result["matches"]
        self.assertNotIn("body", hit)
        item = self.cli("selected", hit["id"], hit["revision"])
        self.assertEqual(item["body"], json.loads(payload)["body"])
        self.assertTrue(item["reference_only"])
        self.assertEqual(self.cli("lookup", data=b'{"q":"zzz-no-such-entry"}')["state"], "no_candidate")
        self.assertEqual(before, inventory(self.root))

    def test_missing_root_and_untrusted_fields(self):
        self.assertEqual(self.cli("lookup", data=b'{"q":"test","root":"other"}',
                                  expected=2)["state"], "invalid_query")
        self.assertEqual(self.cli("lookup", data=b'{"q":"test"}', expected=2)["state"], "unavailable")
        self.assertFalse(self.root.exists())
