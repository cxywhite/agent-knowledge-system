"""Retained, isolated checkpoint samples. Faults only affect new records."""
from dataclasses import replace
import errno
from itertools import count
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from agent_knowledge.storage.safeio import KBError, check_local, inventory, new_root, write_new
from agent_knowledge.tasks import session_checkpoint as cp

LOCAL = Path(__file__).resolve().parents[1] / ".local"
FIRST = cp.Delta(1, 71, "overlap-20")
SECOND = cp.Delta(2, 93, "offline-only")
THIRD = cp.Delta(3, 94, "skipped")


class CheckpointTests(unittest.TestCase):
    run_id = uuid4().hex

    @classmethod
    def setUpClass(cls):
        if not check_local(LOCAL, must_exist=False).exists():
            LOCAL.mkdir()
        cls.area = new_root(LOCAL / f"session-checkpoint-{cls.run_id}")
        cls.cases = count(1)

    def fixture(self):
        store = cp.SyntheticCheckpoints(self.area / f"case-{next(self.cases)}", 11, 2)
        return store, store.create()

    def setUp(self):
        self.store, self.zero = self.fixture()
        self.one = self.store.append(FIRST, known=self.zero)

    def assert_blocked(self, reason):
        before = inventory(self.store.root)
        result = self.store.recover(self.one, received=3)
        self.assertEqual((result.events, result.head, result.issue), ((FIRST,), self.one, reason))
        with self.assertRaisesRegex(KBError, reason):
            self.store.append(SECOND, known=self.one)
        self.assertEqual(inventory(self.store.root), before)

    def test_reopen_retry_and_conflict(self):
        two = self.store.append(SECOND, known=self.one)
        reopened = cp.SyntheticCheckpoints(self.store.root, 11, 2)
        before = inventory(reopened.root)
        self.assertEqual(reopened.append(SECOND, known=self.one), two)
        self.assertEqual(reopened.append(FIRST, known=two), self.one)
        for event in (replace(FIRST, change="overlap-25"), replace(FIRST, sequence=3)):
            with self.assertRaisesRegex(KBError, "id_conflict"):
                reopened.append(event, known=two)
        with self.assertRaisesRegex(KBError, "stale_writer"):
            reopened.append(THIRD, known=self.one)
        self.assertEqual(inventory(reopened.root), before)
        three = reopened.append(THIRD, known=two)
        result = reopened.recover(self.one, received=3)
        self.assertIsNone(result.issue)
        self.assertEqual(result.events, (FIRST, SECOND, THIRD))
        self.assertEqual(result.positions, (self.zero, self.one, two, three))

    def test_missing_input_and_gap(self):
        before = inventory(self.store.root)
        with self.assertRaisesRegex(KBError, "sequence_gap"):
            self.store.append(THIRD, known=self.one)
        self.assertEqual(self.store.recover(self.one, received=2).issue, "missing_input")
        self.assertEqual(self.store.recover(self.one, received=0).issue, "host_behind")
        self.assertEqual(inventory(self.store.root), before)
        write_new(self.store.root, "3.delta", b"gap\n")
        self.assert_blocked("sequence_gap")

    def test_binding_generation_and_synthetic_boundary(self):
        before = inventory(self.store.root)
        for wrong in (replace(self.store, binding=12), replace(self.store, generation=3)):
            with self.assertRaisesRegex(KBError, "binding_mismatch"):
                wrong.recover(self.one, received=1)
            with self.assertRaisesRegex(KBError, "binding_mismatch"):
                wrong.append(SECOND, known=self.one)
        with self.assertRaisesRegex(KBError, "unsafe_fixture"):
            replace(self.store, root=self.area / "other")
        for fields in ({"change": "free text"}, {"sequence": True}, {"event_id": 0}):
            with self.assertRaisesRegex(KBError, "invalid_delta"):
                self.store.append(replace(SECOND, **fields), known=self.one)
        with self.assertRaisesRegex(KBError, "position_required"):
            self.store.recover(None, received=1)
        self.assertEqual(inventory(self.store.root), before)

    def test_old_copy_and_divergent_history(self):
        other, zero = self.fixture()
        one = other.append(FIRST, known=zero)
        two = other.append(SECOND, known=one)
        before = inventory(self.store.root)
        old = self.store.recover(two, received=2)
        self.assertEqual((old.head, old.issue), (one, "stale_tail"))
        with self.assertRaisesRegex(KBError, "stale_tail"):
            self.store.append(SECOND, known=two)
        self.assertEqual(inventory(self.store.root), before)
        fork, start = self.fixture()
        different = fork.append(replace(FIRST, change="overlap-25"), known=start)
        with self.assertRaisesRegex(KBError, "history_mismatch"):
            other.recover(different, received=2)

    def test_spliced_tail_cannot_skip_bad_link(self):
        other, zero = self.fixture()
        one = other.append(replace(FIRST, change="overlap-25"), known=zero)
        two = other.append(SECOND, known=one)
        other.append(THIRD, known=two)
        for name in ("2.delta", "2.commit", "3.delta", "3.commit"):
            write_new(self.store.root, name, (other.root / name).read_bytes())
        self.assert_blocked("chain_mismatch")

    def test_changed_delta_with_original_commit(self):
        other, zero = self.fixture()
        one = other.append(FIRST, known=zero)
        other.append(SECOND, known=one)
        data = (other.root / "2.delta").read_bytes()
        write_new(self.store.root, "2.delta", data.replace(b"offline-only", b"skipped"))
        write_new(self.store.root, "2.commit", (other.root / "2.commit").read_bytes())
        self.assert_blocked("chain_mismatch")

    def test_torn_delta(self):
        write_new(self.store.root, "2.delta", b'{"sequence":2')
        self.assert_blocked("torn_record")

    def test_disk_full_before_delta(self):
        before = inventory(self.store.root)
        with patch.object(cp, "write_new", side_effect=OSError(errno.ENOSPC, "synthetic")):
            with self.assertRaisesRegex(KBError, "disk_full"):
                self.store.append(SECOND, known=self.one)
        self.assertEqual(inventory(self.store.root), before)
        self.assertEqual(self.store.recover(self.one, received=2).issue, "missing_input")

    def fail_commit(self, *, partial):
        def write(root, name, data):
            if name == "2.delta":
                return write_new(root, name, data)
            self.assertEqual(name, "2.commit")
            if partial:
                write_new(root, name, data[:12])
            raise OSError(errno.ENOSPC, "synthetic")

        with patch.object(cp, "write_new", side_effect=write):
            with self.assertRaisesRegex(KBError, "disk_full"):
                self.store.append(SECOND, known=self.one)

    def test_disk_full_before_commit(self):
        self.fail_commit(partial=False)
        self.assert_blocked("uncommitted_delta")

    def test_disk_full_during_commit(self):
        self.fail_commit(partial=True)
        self.assert_blocked("torn_record")
