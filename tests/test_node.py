"""Only isolated, synthetic node stores and read-only packages."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

from agent_knowledge.cli.node import dispatch, stream_hash
from agent_knowledge.records.service import Service
from agent_knowledge.storage.safeio import KBError, canonical, digest, new_root, write_new
from agent_knowledge.storage.store import Store
from agent_knowledge.sync.reader import build

ROOT = Path(__file__).resolve().parents[1]


class Node(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        area = ROOT / ".local"
        area.mkdir(exist_ok=True)
        cls.work = new_root(area / ("node-" + uuid4().hex))
        cls.sources = {p.relative_to(ROOT / "src").as_posix(): (p, digest(p.read_bytes()))
                       for p in (ROOT / "src/agent_knowledge").rglob("*.py")}
        cls.docs = {"example": ("# 清单校验\n小块读取，累计摘要。", ["清单校验"])}
        cls.reader = cls.work / "reader"
        cls.receipt = build(cls.reader, cls.sources, cls.docs)
        cls.pin = cls.receipt["catalog"]
        cls.private = cls.work / "personal"
        cls.service = Service(Store.create(cls.private))
        cls.service.submit(json.loads((ROOT / "examples/record.json").read_bytes()))

    def test_silo(self):
        raw = (ROOT / "examples/query.json").read_bytes()
        def read(command):
            return json.loads(dispatch([command], raw, self.reader / "shared", self.pin, self.private))
        self.assertEqual(read("local")["state"], "review")
        self.assertNotEqual(read("shared")["state"], "review")

    def test_fixed_scope(self):
        for args in (["init"], ["export"], ["shared", "--root"], ["submit"], ["local", ".."]):
            with self.assertRaises(KBError):
                dispatch(args, b"", self.reader / "shared", self.pin, self.private)
        for raw in (b'{"q":"abc","root":"/"}', b'{"q":"abc","q":"abc"}', b"x" * 2049):
            with self.assertRaises(KBError):
                dispatch(["shared"], raw, self.reader / "shared", self.pin, self.private)

    def test_pin_and_size(self):
        with self.assertRaises(KBError):
            dispatch(["check"], b"", self.reader / "shared", "0" * 64, self.private)
        with self.assertRaises(KBError):
            stream_hash(self.reader / "knowledge.pyz", 8)
        bad = new_root(self.work / "wrong")
        write_new(bad, "catalog.json", (self.reader / "shared/catalog.json").read_bytes())
        write_new(bad, "example.md", b"unreviewed")
        with self.assertRaises(KBError):
            dispatch(["check"], b"", bad, self.pin, self.private)

    def test_repeatable_no_overwrite(self):
        self.assertEqual(self.receipt, build(self.work / "second", self.sources, self.docs))
        with self.assertRaises(KBError):
            build(self.reader, self.sources, self.docs)
        with self.assertRaises(KBError):
            build(self.work / "invalid", self.sources, {"../file": ("bad", [])})

    def test_standalone(self):
        args = [sys.executable, "-I", "-X", "utf8", "-B", str(self.reader / "knowledge.pyz")]
        proc = subprocess.run(args + ["shared"], input=canonical({"q": "清单校验"}),
                              cwd=self.work, capture_output=True, check=True, timeout=30)
        self.assertEqual(json.loads(proc.stdout)["paragraphs"], ["小块读取，累计摘要。"])
