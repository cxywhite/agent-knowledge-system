"""SIMULATED I06/I07 evidence; only synthetic objects, no filesystem writes.

Run: python -X utf8 -B -m unittest discover -s tests -p test_backend_guard.py -v
Event gates represent a blocked probe or write; explicit clock values represent
application deadlines. Tests release every gate and join their own threads, with
no sleeps, process creation, termination, network, mount or permission changes.
The hot-path test exercises guard intake/status plus the real pure search module
over an in-memory small body. Durable Service/CLI, OS process lifetime, actual
mount detection/fencing and kernel-blocked I/O are outside this suite's evidence.
"""
from dataclasses import replace
import threading
import unittest
from unittest.mock import patch

from agent_knowledge.storage.backend_guard import BackendGuard, Completion, Limits, MountEvidence, StorageIdentity
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.search.index import build_segment, query_segments


IDENTITY = StorageIdentity("storage-a", "source-a", "same-name-root", 1)


class Probe:
    def __init__(self, evidence=None, *, blocked=False):
        self.evidence = evidence if evidence is not None else MountEvidence(True, IDENTITY)
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        if not blocked:
            self.release.set()

    def observe(self, identity):
        self.calls.append(identity)
        self.entered.set()
        if not self.release.wait(10):
            raise AssertionError("synthetic probe gate was not released")
        return self.evidence


class Executor:
    def __init__(self, *, blocked=False, outcome="committed", payload=b"receipt"):
        self.calls = []
        self.outcome, self.payload = outcome, payload
        self.entered = threading.Event()
        self.release = threading.Event()
        if not blocked:
            self.release.set()

    def write(self, item):
        self.calls.append(item)
        self.entered.set()
        if not self.release.wait(10):
            raise AssertionError("synthetic write gate was not released")
        return Completion(item.ticket.identity, self.outcome, self.payload)


class BackendGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = BackendGuard(IDENTITY)

    def assertCode(self, code, function, *args, **kwargs):
        with self.assertRaises(KBError) as caught:
            function(*args, **kwargs)
        self.assertEqual(code, caught.exception.code)

    def claim_write(self, guard=None, operation_id="one", payload=b"body", now=0):
        guard = guard or self.guard
        guard.enqueue(operation_id, payload)
        ticket = guard._claim(now)
        self.assertIsNotNone(ticket)
        work = guard._authorize(ticket, MountEvidence(True, ticket.identity))
        self.assertEqual(payload, work.payload)
        return ticket

    def complete(self, guard=None, operation_id="one", payload=b"body", now=0):
        guard = guard or self.guard
        ticket = self.claim_write(guard, operation_id, payload, now)
        guard._complete(ticket, Completion(ticket.identity, "committed", b"receipt"))
        return guard.reconcile(operation_id)

    def start_worker(self, guard, probe, executor):
        worker = threading.Thread(target=guard._run_one, args=(probe, executor), kwargs={"now": 0})
        worker.start()
        return worker

    def test_i06_missing_mount_same_name_directory_and_identity_mismatches(self):
        cases = [
            (MountEvidence(False, None), "missing_mount"),
            (MountEvidence(False, IDENTITY), "missing_mount"),  # same-name directory
            (MountEvidence(True, None), "storage_identity_mismatch"),
            *[(MountEvidence(True, replace(IDENTITY, **{field: value})), "storage_identity_mismatch")
              for field, value in (("storage_id", "other-storage"), ("source_id", "other-source"),
                                   ("root_id", "other-root"), ("epoch", 2))],
        ]
        for evidence, reason in cases:
            with self.subTest(evidence=evidence):
                guard, executor = BackendGuard(IDENTITY), Executor()
                before = guard.enqueue("one", b"retained original")
                with patch("builtins.open", side_effect=AssertionError("file access")), \
                        patch("pathlib.Path.mkdir", side_effect=AssertionError("fallback directory")), \
                        patch("pathlib.Path.stat", side_effect=AssertionError("path probe")):
                    state = guard._run_one(Probe(evidence), executor, now=0)
                self.assertEqual("queued", state["state"])
                self.assertEqual(reason, state["reason"])
                self.assertEqual(before["payload_digest"], state["payload_digest"])
                self.assertEqual([], executor.calls)
                self.assertEqual(1, guard.status()["queue_count"])
                self.assertEqual(len(b"retained original"), guard.status()["queue_bytes"])
                self.assertEqual(0, guard.status()["active_workers"])
                self.assertFalse(guard.status()["mount_verified"])

    def test_i06_recovery_requires_new_probe_and_same_original_payload(self):
        self.guard.enqueue("one", b"body")
        executor = Executor()
        self.guard._run_one(Probe(MountEvidence(False, None)), executor, now=0)
        self.guard._run_one(Probe(), executor, now=1)
        self.assertEqual(1, len(executor.calls))
        self.assertEqual("completion_pending", self.guard.status("one")["state"])
        self.assertIsNone(self.guard.active_result("one"))
        self.assertEqual("completed", self.guard.reconcile("one")["state"])
        self.assertEqual(b"receipt", self.guard.active_result("one"))
        self.assertEqual(2, self.guard.status("one")["attempts"])

    def test_epoch_change_while_probe_is_blocked_prevents_write(self):
        probe, executor = Probe(blocked=True), Executor()
        self.guard.enqueue("one", b"body")
        worker = self.start_worker(self.guard, probe, executor)
        try:
            self.assertTrue(probe.entered.wait(5))
            self.guard._set_binding(replace(IDENTITY, source_id="source-b", epoch=2))
        finally:
            probe.release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual([], executor.calls)
        self.assertEqual("stale_epoch", self.guard.status("one")["reason"])
        self.assertEqual("queued", self.guard.status("one")["state"])
        self.assertEqual(0, self.guard.status()["active_workers"])

    def test_i07_timeout_keeps_slots_and_bytes_no_replacements_under_load(self):
        guard = BackendGuard(IDENTITY, Limits(max_workers=5, max_blocked_workers=2,
                             max_queue_count=6, max_queue_bytes=12, max_in_flight_bytes=4))
        probes = [Probe(), Probe()]
        executors = [Executor(blocked=True), Executor(blocked=True)]
        workers = []
        try:
            for number in range(2):
                guard.enqueue("op" + str(number), b"xx")
                workers.append(self.start_worker(guard, probes[number], executors[number]))
                self.assertTrue(executors[number].entered.wait(5))
            self.assertEqual(0, guard.expire(4)["blocked_workers"])
            timed_out = guard.expire(5)
            self.assertEqual(2, timed_out["active_workers"])
            self.assertEqual(2, timed_out["blocked_workers"])
            self.assertEqual(4, timed_out["in_flight_bytes"])
            for number in range(2, 6):
                guard.enqueue("op" + str(number), b"xx")
            idle_probe, idle_executor = Probe(), Executor()
            for number in range(100):
                self.assertIsNone(guard._run_one(idle_probe, idle_executor, now=5))
                self.assertCode("capacity_blocked", guard.enqueue, "excess" + str(number), b"x")
                guard.expire(5)
            self.assertEqual([], idle_probe.calls)
            self.assertEqual([], idle_executor.calls)
            self.assertEqual(2, guard.status()["dispatches"])
            self.assertEqual(6, guard.status()["queue_count"])
            self.assertEqual(12, guard.status()["queue_bytes"])
            for number in range(2):
                result = guard.reconcile("op" + str(number))
                self.assertEqual("in_flight_unknown", result["state"])
                self.assertTrue(result["slot_held"])
                self.assertEqual(1, guard.enqueue("op" + str(number), b"xx")["attempts"])
        finally:
            for executor in executors:
                executor.release.set()
            for worker in workers:
                worker.join(5)
                self.assertFalse(worker.is_alive())
        self.assertEqual(0, guard.status()["active_workers"])
        self.assertEqual(0, guard.status()["in_flight_bytes"])
        self.assertEqual(6, guard.status()["queue_count"])
        for number in range(2):
            self.assertEqual("completed", guard.reconcile("op" + str(number))["state"])
        self.assertEqual(4, guard.status()["queue_count"])

    def test_i07_blocked_probe_uses_same_cap_and_cannot_write_after_timeout(self):
        guard = BackendGuard(IDENTITY, Limits(max_workers=1, max_blocked_workers=4))
        probe, executor = Probe(blocked=True), Executor()
        guard.enqueue("one", b"body")
        worker = self.start_worker(guard, probe, executor)
        try:
            self.assertTrue(probe.entered.wait(5))
            self.assertEqual(1, guard.expire(5)["blocked_workers"])
            guard.enqueue("two", b"more")
            self.assertIsNone(guard._claim(5))
            self.assertEqual("probe", guard.status("one")["phase"])
        finally:
            probe.release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual([], executor.calls)
        self.assertEqual("queued", guard.status("one")["state"])
        self.assertEqual("wait_expired_before_write", guard.status("one")["reason"])
        self.assertEqual(0, guard.status()["active_workers"])

    def test_i07_local_start_intake_status_read_search_finish_before_gate_release(self):
        for phase in ("probe", "write"):
            with self.subTest(phase=phase):
                guard = BackendGuard(IDENTITY, Limits(max_workers=1))
                probe = Probe(blocked=phase == "probe")
                executor = Executor(blocked=phase == "write")
                gate = probe if phase == "probe" else executor
                guard.enqueue("remote", b"remote body")
                worker = self.start_worker(guard, probe, executor)
                local_done, errors, local_results = threading.Event(), [], []

                def local_hot_operations():
                    try:
                        # This is a synthetic local small-body record, not a Store acknowledgement.
                        local = {"id": "local-entry", "revision": "local-revision",
                                 "body": "local hot body", "meta": {"title": "hot query"}}
                        fresh = BackendGuard(IDENTITY)
                        self.assertEqual(0, fresh.status()["dispatches"])
                        self.assertEqual(1, guard.expire(5)["blocked_workers"])
                        queued = guard.enqueue("local", canonical(local))
                        self.assertEqual("queued", queued["state"])
                        self.assertIsNone(queued["local_ack"])
                        segment = build_segment([local])
                        hits = query_segments([segment], "hot query", {("local-entry", "local-revision")})
                        self.assertEqual("local-entry", hits[0]["id"])
                        self.assertEqual("local hot body", local["body"])
                        self.assertEqual("in_flight_unknown", guard.status("remote")["state"])
                        local_results.append(queued["payload_digest"])
                    except BaseException as error:
                        errors.append(error)
                    finally:
                        local_done.set()

                hot = None
                try:
                    self.assertTrue(gate.entered.wait(5))
                    hot = threading.Thread(target=local_hot_operations)
                    hot.start()
                    self.assertTrue(local_done.wait(5), "local operations waited on the backend")
                    self.assertFalse(gate.release.is_set())
                    self.assertTrue(worker.is_alive())
                    self.assertEqual([], errors)
                    self.assertEqual(1, len(local_results))
                finally:
                    probe.release.set()
                    executor.release.set()
                    worker.join(5)
                    if hot is not None:
                        hot.join(5)
                self.assertFalse(worker.is_alive())
                self.assertFalse(hot is not None and hot.is_alive())

    def test_count_bytes_and_history_budgets_are_independent(self):
        cases = [
            Limits(max_queue_count=1),
            Limits(max_queue_bytes=4),
            Limits(max_records=1),
            Limits(max_result_bytes=2, max_retained_bytes=6),
        ]
        for limits in cases:
            with self.subTest(limits=limits):
                guard = BackendGuard(IDENTITY, limits)
                guard.enqueue("one", b"1234")
                before = guard.status()
                self.assertCode("capacity_blocked", guard.enqueue, "two", b"x")
                self.assertEqual(before, guard.status())
                self.assertEqual("queued", guard.enqueue("one", b"1234")["state"])
        self.assertCode("capacity_blocked", BackendGuard(IDENTITY, Limits(max_in_flight_bytes=3)).enqueue,
                        "large", b"1234")

    def test_aggregate_in_flight_bytes_stay_reserved_on_timeout(self):
        guard = BackendGuard(IDENTITY, Limits(max_workers=3, max_blocked_workers=3,
                                             max_in_flight_bytes=5))
        ticket = self.claim_write(guard, payload=b"123")
        guard.enqueue("two", b"456")
        self.assertIsNone(guard._claim(0))
        guard.expire(5)
        self.assertIsNone(guard._claim(5))
        self.assertEqual(3, guard.status()["in_flight_bytes"])
        guard._complete(ticket, Completion(IDENTITY, "committed"))
        self.assertEqual("two", guard._claim(5).operation_id)
        self.assertEqual(2, guard.status()["queue_count"])

    def test_terminal_records_remain_bounded_and_idempotent(self):
        guard = BackendGuard(IDENTITY, Limits(max_queue_count=1, max_records=2))
        self.complete(guard, "one")
        self.assertEqual(0, guard.status()["queue_count"])
        self.complete(guard, "two")
        self.assertCode("capacity_blocked", guard.enqueue, "three", b"body")
        self.assertEqual("completed", guard.enqueue("one", b"body")["state"])
        self.assertCode("idempotency_conflict", guard.enqueue, "one", b"changed")
        self.assertEqual(2, guard.status()["retained_count"])
        self.assertEqual(2 * (4 + Limits().max_result_bytes), guard.status()["retained_reserved_bytes"])

    def test_refused_probe_attempts_are_bounded(self):
        guard = BackendGuard(IDENTITY, Limits(max_attempts=2))
        guard.enqueue("one", b"body")
        probe, executor = Probe(MountEvidence(False, None)), Executor()
        for number in range(20):
            guard._run_one(probe, executor, now=number)
        self.assertEqual(2, len(probe.calls))
        self.assertEqual([], executor.calls)
        self.assertEqual("attempt_limit", guard.status("one")["reason"])
        self.assertEqual(1, guard.status()["queue_count"])

    def test_completion_reconcile_is_explicit_and_repeatable(self):
        ticket = self.claim_write()
        receipt = Completion(IDENTITY, "committed", b"receipt")
        self.guard.expire(5)
        self.guard._complete(ticket, receipt)
        self.assertEqual("completion_pending", self.guard.status("one")["state"])
        self.assertIsNone(self.guard.active_result("one"))
        self.assertEqual(1, self.guard.status()["queue_count"])
        self.guard.reconcile("one")
        before = self.guard.status()
        self.guard._complete(ticket, receipt)
        self.guard.reconcile("one")
        self.assertEqual(before, self.guard.status())
        self.assertEqual(b"receipt", self.guard.active_result("one"))
        self.assertIsNone(self.guard._claim(5))

    def test_unknown_effect_after_worker_stops_never_requeues_original(self):
        ticket = self.claim_write()
        self.guard.expire(5)
        self.assertCode("backend_worker_still_live", self.guard._resolve, "one",
                        Completion(IDENTITY, "committed"))
        self.guard._complete(ticket, Completion(IDENTITY, "unknown"))
        state = self.guard.reconcile("one")
        self.assertEqual("in_flight_unknown", state["state"])
        self.assertFalse(state["slot_held"])
        self.assertEqual(1, self.guard.status()["queue_count"])
        self.assertIsNone(self.guard._claim(5))
        self.assertEqual(1, self.guard.enqueue("one", b"body")["attempts"])
        self.guard._resolve("one", Completion(IDENTITY, "committed", b"original receipt"))
        self.assertIsNone(self.guard.active_result("one"))
        self.guard.reconcile("one")
        self.assertEqual(b"original receipt", self.guard.active_result("one"))

    def test_late_old_source_result_is_quarantined_and_queue_stays_bound(self):
        ticket = self.claim_write()
        self.guard.enqueue("old-queued", b"original")
        new_identity = replace(IDENTITY, source_id="source-b", epoch=2)
        self.guard._set_binding(new_identity)
        self.guard._complete(ticket, Completion(IDENTITY, "committed", b"old receipt"))
        self.assertEqual("quarantined", self.guard.reconcile("one")["state"])
        self.assertIsNone(self.guard.active_result("one"))
        self.assertIsNone(self.guard._claim(0))
        self.assertEqual(1, self.guard.status("old-queued")["identity"]["epoch"])
        self.assertEqual("stale_epoch", self.guard.status("old-queued")["reason"])
        self.assertEqual(2, self.guard.status()["queue_count"])
        self.guard.enqueue("new", b"new payload")
        executor = Executor()
        self.guard._run_one(Probe(MountEvidence(True, new_identity)), executor, now=0)
        self.assertEqual("completed", self.guard.reconcile("new")["state"])
        self.assertEqual(new_identity, executor.calls[0].ticket.identity)
        self.assertIsNone(self.guard.active_result("one"))

    def test_old_result_remains_fenced_after_same_source_returns(self):
        ticket = self.claim_write()
        self.guard.enqueue("probe", b"probe candidate")
        self.guard._run_one(Probe(MountEvidence(False, None)), Executor(), now=0)
        self.guard._run_one(Probe(), Executor(), now=1)
        self.guard._complete(ticket, Completion(IDENTITY, "committed", b"old receipt"))
        self.assertEqual("quarantined", self.guard.reconcile("one")["state"])
        self.assertIsNone(self.guard.active_result("one"))
        self.assertEqual("completed", self.guard.reconcile("probe")["state"])

    def test_accepted_result_hidden_on_identity_failure_and_on_binding_change(self):
        for changed_binding in (False, True):
            with self.subTest(changed_binding=changed_binding):
                guard = BackendGuard(IDENTITY)
                self.complete(guard)
                self.assertEqual(b"receipt", guard.active_result("one"))
                if changed_binding:
                    guard._set_binding(replace(IDENTITY, epoch=2))
                else:
                    guard.enqueue("probe", b"candidate")
                    guard._run_one(Probe(MountEvidence(True, replace(IDENTITY, source_id="wrong"))),
                                   Executor(), now=0)
                    guard._run_one(Probe(), Executor(), now=1)
                self.assertIsNone(guard.active_result("one"))
                self.assertFalse(guard.status("one")["result_active"])

    def test_wrong_result_identity_cannot_activate(self):
        ticket = self.claim_write()
        self.guard._complete(ticket, Completion(replace(IDENTITY, source_id="wrong"),
                                               "committed", b"wrong receipt"))
        self.assertEqual("quarantined", self.guard.reconcile("one")["state"])
        self.assertIsNone(self.guard.active_result("one"))
        self.assertEqual(1, self.guard.status()["queue_count"])

    def test_completion_from_previous_attempt_cannot_release_current_slot(self):
        self.guard.enqueue("one", b"body")
        old = self.guard._claim(0)
        self.guard._authorize(old, MountEvidence(False, None))
        current = self.guard._claim(1)
        self.guard._authorize(current, MountEvidence(True, IDENTITY))
        self.assertCode("stale_backend_ticket", self.guard._complete, old, Completion(IDENTITY, "not_written"))
        self.assertEqual(1, self.guard.status()["active_workers"])
        self.assertEqual(2, self.guard.status("one")["attempts"])

    def test_not_written_is_terminal_and_never_retried_automatically(self):
        ticket = self.claim_write()
        self.guard._complete(ticket, Completion(IDENTITY, "not_written"))
        self.assertEqual("failed", self.guard.reconcile("one")["state"])
        self.assertEqual(0, self.guard.status()["queue_count"])
        self.assertIsNone(self.guard._claim(0))
        self.assertIsNone(self.guard.active_result("one"))

    def test_adapter_exception_and_bad_reply_keep_unknown_slot(self):
        class RaisingProbe:
            def observe(self, identity):
                raise OSError("synthetic private detail")

        class RaisingExecutor:
            def write(self, item):
                raise OSError("synthetic private detail")

        class BadExecutor:
            def write(self, item):
                return {"outcome": "committed", "command": "untrusted data"}

        for probe, executor in ((RaisingProbe(), Executor()), (Probe(), RaisingExecutor()),
                                (Probe(), BadExecutor()), (Probe(), Executor(payload=b"x" * 16385))):
            with self.subTest(executor=type(executor).__name__, probe=type(probe).__name__):
                guard = BackendGuard(IDENTITY, Limits(max_workers=1))
                guard.enqueue("one", b"body")
                state = guard._run_one(probe, executor, now=0)
                self.assertEqual("in_flight_unknown", state["state"])
                self.assertEqual("worker_outcome_unknown", state["reason"])
                self.assertTrue(state["slot_held"])
                self.assertNotIn(b"synthetic private detail", canonical(state))
                self.assertIsNone(guard._claim(0))
                ticket = guard._slots["one"]
                guard._complete(ticket, Completion(IDENTITY, "not_written"))
                self.assertEqual(0, guard.status()["active_workers"])

    def test_invalid_evidence_cannot_enable_writes(self):
        self.guard.enqueue("one", b"body")
        executor = Executor()
        state = self.guard._run_one(Probe({"mounted": True, "identity": IDENTITY}), executor, now=0)
        self.assertEqual("invalid_mount_evidence", state["reason"])
        self.assertEqual([], executor.calls)

    def test_public_payloads_cannot_select_identity_or_execute_code(self):
        called = []
        self.assertCode("invalid_backend_payload", self.guard.enqueue, "one", lambda: called.append(True))
        self.assertCode("invalid_backend_payload", self.guard.enqueue, "one", {"executor": "arbitrary"})
        self.assertCode("invalid_backend_name", self.guard.enqueue, "../path", b"body")
        self.assertEqual([], called)
        opaque = canonical({"command": "inert data", "storage_id": "wrong", "epoch": 999,
                            "mounted": True, "trusted": True})
        self.guard.enqueue("one", opaque)
        executor = Executor()
        self.guard._run_one(Probe(MountEvidence(False, None)), executor, now=0)
        self.assertEqual([], executor.calls)
        self.assertEqual(1, self.guard.status("one")["identity"]["epoch"])
        self.assertEqual(opaque, self.guard._requests["one"].payload)

    def test_status_is_detached_json_and_never_claims_real_backend_or_durable_ack(self):
        self.guard.enqueue("one", b"body")
        status = self.guard.status()
        self.assertEqual("simulated", status["evidence"])
        self.assertFalse(status["real_backend_enabled"])
        self.assertIsNone(status["operations"]["one"]["local_ack"])
        canonical(status)
        status["identity"]["epoch"] = 99
        status["operations"]["one"]["state"] = "completed"
        self.assertEqual(1, self.guard.status()["identity"]["epoch"])
        self.assertEqual("queued", self.guard.status("one")["state"])

    def test_monotonic_epochs_clock_and_bounded_configuration(self):
        for identity in (IDENTITY, replace(IDENTITY, source_id="changed")):
            self.assertCode("stale_epoch", self.guard._set_binding, identity)
        self.assertCode("invalid_backend_epoch", StorageIdentity, "s", "s", "r", True)
        for limits in ({"max_workers": 0}, {"max_blocked_workers": True}, {"max_attempts": -1}):
            self.assertCode("invalid_backend_limit", Limits, **limits)
        for now in (float("nan"), float("inf"), -1, True):
            self.assertCode("invalid_backend_time", self.guard.expire, now)
        self.guard.expire(5)
        self.assertCode("backend_clock_regression", self.guard.expire, 4)
        self.assertCode("unknown_backend_operation", self.guard.status, "absent")


if __name__ == "__main__":
    unittest.main()
