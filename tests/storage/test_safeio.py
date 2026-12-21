import copy
import json
from pathlib import Path
import unittest
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest, inventory, new_root, read_bytes, safe_path, write_new
from agent_knowledge.storage.store import Store

BASE = Path(__file__).resolve().parents[2]


class SafeIOTests(unittest.TestCase):
    def setUp(self):
        evidence = BASE / ".local"; evidence.mkdir(exist_ok=True)
        self.root = new_root(evidence / ("safeio-" + uuid.uuid4().hex))

    def test_windows_path_escape_and_aliases_refused(self):
        for name in ("../escape", "/absolute/escape", "C:escape", "C:/escape", "//server/share", "a\\b",
                     "data:stream", "NUL.txt", "COM1.log", "LPT9", "a.", "a ", "a//b", "./b", "a/../b"):
            with self.subTest(name=name), self.assertRaises(KBError):
                safe_path(self.root, name)
        self.assertEqual([], inventory(self.root))

    def test_exclusive_write_never_replaces(self):
        write_new(self.root, "sample.txt", b"original sample")
        before = inventory(self.root)
        with self.assertRaises(KBError):
            write_new(self.root, "sample.txt", b"replacement")
        self.assertEqual(before, inventory(self.root))
        self.assertEqual(b"original sample", read_bytes(self.root, "sample.txt"))

    def test_relocated_store_cannot_inherit_live_identity(self):
        source = Store.create(self.root / "source")
        clone = new_root(self.root / "clone")
        for row in inventory(source.root):
            write_new(clone, row["path"], read_bytes(source.root, row["path"]))
        with self.assertRaises(KBError) as caught:
            Store(clone)
        self.assertEqual("storage_identity_mismatch", caught.exception.code)

    def test_complete_marker_with_missing_dependency_fails_closed(self):
        store = Store.create(self.root / "node")
        payload = {"format": 1, "sequence": 1, "previous": "0" * 64,
                   "manifest": {"path": "manifests/absent.json", "size": 2, "sha256": digest(b"{}")}}
        write_new(store.root, "commits/000000000001-sample.json", canonical({
            "payload": payload, "length": len(canonical(payload)), "digest": digest(canonical(payload))}))
        with self.assertRaises(KBError) as caught:
            store.snapshot()
        self.assertEqual("integrity_error", caught.exception.code)

    def test_duplicate_valid_sequence_never_selects_by_time(self):
        store = Store.create(self.root / "node")
        with store.locked():
            store.append({"type": "sample"})
        marker = next((store.root / "commits").glob("*.json"))
        write_new(store.root, "commits/000000000001-copy.json", marker.read_bytes())
        with self.assertRaises(KBError) as caught:
            Store(store.root).snapshot()
        self.assertEqual("integrity_error", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
