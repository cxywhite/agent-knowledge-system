"""Bounded P2 OFFLINE protocol model; all reviewer decisions are synthetic inputs.

Simulator.create(absent_path) initializes an isolated Store. Simulator(Store(path))
replays it. submit(node, change_id, revision, payload, scope='demo', dependencies=())
appends a contribution; its ID is scoped by node/space/change/revision. Payload is
opaque JSON data. Accepted/disputed items require already accepted dependencies.
review(candidate_id, disposition) records a synthetic exact review. begin(op_id,
{candidate_id: review_id}) admits work; finish(op_id) delivers its original result.
integrate combines those two steps. Deferred candidates can receive a later review;
other dispositions are terminal. Disputed content enters main with a visible flag.
reconcile(op_id) only reads. unknown(op_id) blocks retries until resolve(op_id,
apply=True/False) explicitly supplies a synthetic original outcome. cancel abandons
an uncompleted operation, preserving its candidates and journal. Operation IDs are
authority-wide. Results are journaled and checked on replay; IDs never mutate.

close_intake -> finish/resolve outstanding work -> seal -> copy_to(NEW path) ->
activate(copy_path) models migration. Initial copies can be made before closing;
activation requires the exact final journal, including receipts and pending state.
All handles consult ONE authoritative Store, whose lock/epoch models fencing; the
destination is a verified checkpoint replica, not an independently fenced backend.
Old handles cannot write, even on duplicate requests. policy(revision) is a trusted
fixture control, never derived from payloads. No semantic AI reviewer, transport,
Git adapter, authentication, content merge, feedback service or production failover
is implemented. All files are retained; Store budgets and the constants below bound
the model. run_demo(target) creates new roots and returns exact lineage evidence.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from agent_knowledge.storage.safeio import KBError, canonical, digest, new_root, write_new
from agent_knowledge.storage.store import Store, ZERO

MAX_EVENTS, MAX_BATCH, MAX_PAYLOAD = 256, 16, 8192
DISPOSITIONS = {"accepted", "disputed", "rejected", "deferred", "superseded"}


def _require(condition, code):
    if not condition:
        raise KBError(code)


def _name(value):
    _require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value),
             "invalid_simulation_name")
    return value


def _json(value):
    try:
        raw = canonical(value)
        _require(len(raw) <= MAX_PAYLOAD * 2, "size_limit")
        return json.loads(raw)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise KBError("invalid_simulation_data") from None


def _binding(state, candidate_id):
    _require(candidate_id in state["candidates"], "unknown_candidate")
    c = state["candidates"][candidate_id]
    return {"candidate_id": candidate_id, "candidate_digest": c["candidate_digest"],
            "payload_digest": c["source_digest"], "base_head": state["main_head"],
            "policy_revision": state["policy_revision"], "policy_sequence": state["policy_sequence"], "scope": c["scope"],
            "epoch": state["epoch"], "dependency_results": {
                dep: ({"disposition": state["receipts"][dep]["disposition"],
                       "receipt_digest": digest(canonical(state["receipts"][dep]))}
                      if dep in state["receipts"] else None) for dep in c["dependencies"]}}


def _checked_reviews(state, selections):
    _require(isinstance(selections, dict) and 0 < len(selections) <= MAX_BATCH, "invalid_batch")
    _require(all(isinstance(cid, str) and isinstance(rid, str) for cid, rid in selections.items()), "invalid_batch")
    result = []
    for cid, rid in sorted(selections.items()):
        review = state["reviews"].get(rid)
        _require(review is not None and review["binding"] == _binding(state, cid), "stale_review")
        previous = state["receipts"].get(cid)
        _require(previous is None or previous["disposition"] == "deferred", "candidate_terminal")
        if review["disposition"] in {"accepted", "disputed"}:
            _require(all(r and r["disposition"] == "accepted"
                         for r in review["binding"]["dependency_results"].values()), "dependency_unaccepted")
        result.append((cid, rid, review))
    return result


def _step(s, epoch, action, d):
    _require(epoch == s["epoch"], "stale_epoch")
    if action in {"submit", "review", "begin", "policy"}:
        _require(s["phase"] == "open", "intake_closed")
    if action == "submit":
        cid = digest(canonical([d[k] for k in ("node", "scope", "change_id", "candidate_revision")]))
        request_digest = digest(canonical(d))
        if cid in s["candidates"]:
            _require(s["candidates"][cid]["request_digest"] == request_digest, "idempotency_conflict")
            return s["candidates"][cid]
        _require(all(dep in s["candidates"] and s["candidates"][dep]["scope"] == d["scope"]
                     for dep in d["dependencies"]), "invalid_dependency")
        branch = digest(canonical([d["node"], d["scope"]]))
        c = dict(d, candidate_id=cid, request_digest=request_digest,
                 source_digest=digest(canonical(d["payload"])), node_parent=s["nodes"].get(branch, ZERO))
        c["candidate_digest"] = digest(canonical(c))
        c["source_commit"] = digest(canonical({"kind": "node", "candidate": c["candidate_digest"],
                                               "parent": c["node_parent"]}))
        s["candidates"][cid] = c
        s["nodes"][branch] = c["source_commit"]
        return c
    if action == "review":
        _require(isinstance(d["disposition"], str) and d["disposition"] in DISPOSITIONS, "invalid_disposition")
        _require(isinstance(d["candidate_id"], str), "unknown_candidate")
        review = {"binding": _binding(s, d["candidate_id"]), "disposition": d["disposition"],
                  "synthetic": True, "reviewer": "synthetic-fixture"}
        rid = digest(canonical(review))
        s["reviews"][rid] = review
        return dict(review, review_id=rid)
    if action == "begin":
        op = d["operation_id"]
        if op in s["operations"]:
            _require(s["operations"][op]["selections"] == d["selections"], "idempotency_conflict")
            return s["operations"][op]
        _checked_reviews(s, d["selections"])
        busy = {cid for o in s["operations"].values() if o["state"] in {"pending", "unknown"}
                for cid in o["selections"]}
        _require(not busy.intersection(d["selections"]), "candidate_in_flight")
        s["operations"][op] = {"operation_id": op, "selections": d["selections"], "state": "pending"}
        return s["operations"][op]
    if action in {"finish", "unknown", "cancel", "resolve"}:
        _require(d["operation_id"] in s["operations"], "unknown_operation")
        op = s["operations"][d["operation_id"]]
        if op["state"] in {"completed", "cancelled"}:
            return op
        _require(s["phase"] != "sealed", "intake_closed")
        if action == "unknown":
            op["state"] = "unknown"
            return op
        if action == "resolve":
            _require(op["state"] == "unknown" and type(d["apply"]) is bool, "invalid_resolution")
        else:
            _require(op["state"] != "unknown", "execution_unknown")
        if action == "cancel" or (action == "resolve" and not d["apply"]):
            op["state"] = "cancelled"
            return op
        reviews = _checked_reviews(s, op["selections"])
        approved = [(cid, rid) for cid, rid, r in reviews if r["disposition"] in {"accepted", "disputed"}]
        commit = None
        if approved:
            main = {"parent": s["main_head"], "epoch": epoch, "policy_revision": s["policy_revision"],
                    "candidates": [cid for cid, _ in approved], "reviews": [rid for _, rid in approved],
                    "payload_digests": {cid: s["candidates"][cid]["source_digest"] for cid, _ in approved}}
            commit = digest(canonical(main))
            s["main"].append(dict(main, commit=commit))
            s["main_head"] = commit
        receipts = []
        for cid, rid, review in reviews:
            c = s["candidates"][cid]
            included = review["disposition"] in {"accepted", "disputed"}
            receipt = {k: c[k] for k in ("candidate_id", "node", "scope", "change_id", "candidate_revision", "source_digest")}
            receipt.update(disposition=review["disposition"], operation_id=d["operation_id"],
                           result_entry_revisions=[{"id": cid, "revision": c["source_digest"]}] if included else [],
                           integration_commit=commit if included else None, review_id=rid,
                           policy_revision=s["policy_revision"], epoch=epoch,
                           dependency_results=review["binding"]["dependency_results"])
            s["receipts"][cid] = receipt
            receipts.append(receipt)
        op.update(state="completed", receipts=receipts, integration_commit=commit)
        return op
    if action == "policy":
        if s["policy_revision"] != d["revision"]:
            s["policy_sequence"] += 1
        s["policy_revision"] = d["revision"]
    elif action == "close":
        _require(s["phase"] in {"open", "closing"}, "intake_closed")
        s["phase"] = "closing"
    elif action == "seal":
        _require(s["phase"] in {"closing", "sealed"}, "intake_not_closed")
        _require(all(o["state"] in {"completed", "cancelled"} for o in s["operations"].values()),
                 "operations_unresolved")
        s["phase"] = "sealed"
    elif action == "activate":
        _require(s["phase"] == "sealed", "migration_unfinished")
        s.update(epoch=epoch + 1, phase="open", activation=d)
    else:
        raise KBError("unsupported_simulation_action")
    return {"epoch": s["epoch"], "phase": s["phase"], "policy_revision": s["policy_revision"]}


def _events(snapshot):
    return [{k: v for k, v in row["event"].items() if k != "_objects"} for row in snapshot["events"]]


def _replay(snapshot):
    events = _events(snapshot)
    _require(0 < len(events) <= MAX_EVENTS, "invalid_simulation_store")
    _require(events[0].get("simulation") == 1 and events[0].get("action") == "init", "invalid_simulation_store")
    s = {"epoch": 1, "phase": "open", "policy_revision": events[0]["policy_revision"], "policy_sequence": 1,
         "main_head": ZERO, "main": [], "nodes": {}, "candidates": {}, "reviews": {},
         "receipts": {}, "operations": {}}
    try:
        for index, event in enumerate(events[1:], 1):
            _require(event["simulation"] == 1, "invalid_simulation_store")
            if event["action"] == "activate":
                d = event["data"]
                _require(d["sequence"] == index and d["checkpoint"] == snapshot["events"][index - 1]["commit"]
                         and d["events_digest"] == digest(canonical(events[:index])), "checkpoint_mismatch")
            result = _step(s, event["epoch"], event["action"], event["data"])
            if "result" in event:  # Earlier retained development fixtures had command-only events.
                _require(result == event["result"], "receipt_mismatch")
    except (KBError, KeyError, TypeError, ValueError):
        raise KBError("integrity_error", "invalid simulation journal") from None
    return s


class Simulator:
    """Fixture-only authority handle; epoch is pinned until successful activation."""

    @classmethod
    def create(cls, root: Path, policy_revision="synthetic-policy-1"):
        _name(policy_revision)
        store = Store.create(root)
        with store.locked():
            store.append({"simulation": 1, "action": "init", "policy_revision": policy_revision})
        return cls(store)

    def __init__(self, store: Store, epoch=None):
        self.store = store
        self.epoch = self.state()["epoch"] if epoch is None else epoch

    def state(self):
        with self.store.locked():
            return _replay(self.store.snapshot())

    def _write(self, action, **data):
        data = _json(data)
        with self.store.locked():
            snapshot = self.store.snapshot()
            state = _replay(snapshot)
            before = canonical(state)
            result = _step(state, self.epoch, action, data)
            if canonical(state) != before:
                _require(snapshot["sequence"] < MAX_EVENTS, "simulation_capacity")
                self.store.append({"simulation": 1, "epoch": self.epoch, "action": action, "data": data, "result": result})
                _require(_replay(self.store.snapshot()) == state, "integrity_error")
            return result

    def submit(self, node, change_id, candidate_revision, payload, *, scope="demo", dependencies=()):
        for value in (node, scope, change_id, candidate_revision):
            _name(value)
        payload = _json(payload)
        _require(len(canonical(payload)) <= MAX_PAYLOAD, "size_limit")
        _require(isinstance(dependencies, (tuple, list)) and len(dependencies) <= MAX_BATCH
                 and all(isinstance(d, str) for d in dependencies), "invalid_dependency")
        return self._write("submit", node=node, scope=scope, change_id=change_id,
                           candidate_revision=candidate_revision, payload=payload, dependencies=sorted(set(dependencies)))

    def review(self, candidate_id, disposition):
        return self._write("review", candidate_id=candidate_id, disposition=disposition)

    def begin(self, operation_id, selections):
        return self._write("begin", operation_id=_name(operation_id), selections=selections)

    def finish(self, operation_id):
        return self._write("finish", operation_id=_name(operation_id))

    def integrate(self, operation_id, selections):
        self.begin(operation_id, selections)
        return self.finish(operation_id)

    def unknown(self, operation_id):
        return self._write("unknown", operation_id=_name(operation_id))

    def resolve(self, operation_id, *, apply):
        return self._write("resolve", operation_id=_name(operation_id), apply=apply)

    def cancel(self, operation_id):
        return self._write("cancel", operation_id=_name(operation_id))

    def reconcile(self, operation_id):
        return self.state()["operations"].get(_name(operation_id), {"state": "not_admitted"})

    def policy(self, revision):
        return self._write("policy", revision=_name(revision))

    def close_intake(self):
        return self._write("close")

    def seal(self):
        return self._write("seal")

    def copy_to(self, target: Path):
        """Copy the entire verified journal into a NEW retained checkpoint Store."""
        with self.store.locked():
            snapshot = self.store.snapshot()
            _replay(snapshot)
            checkpoint = {"simulation_copy": 1, "source_id": self.store.identity["storage_id"],
                          "generation": snapshot["generation"], "sequence": snapshot["sequence"],
                          "events": _events(snapshot)}
            replica = Store.create(target)
            with replica.locked():
                replica.append(checkpoint)
            return {k: v for k, v in checkpoint.items() if k != "events"}

    def activate(self, target: Path):
        replica = Store(target)
        _require(replica.identity["storage_id"] != self.store.identity["storage_id"], "checkpoint_mismatch")
        with self.store.locked():
            snapshot = self.store.snapshot()
            state = _replay(snapshot)
            _require(self.epoch == state["epoch"], "stale_epoch")
            _require(state["phase"] == "sealed", "migration_unfinished")
            with replica.locked():
                copied = _events(replica.snapshot())
            expected = {"simulation_copy": 1, "source_id": self.store.identity["storage_id"],
                        "generation": snapshot["generation"], "sequence": snapshot["sequence"], "events": _events(snapshot)}
            _require(copied == [expected], "checkpoint_mismatch")
            _require(snapshot["sequence"] < MAX_EVENTS, "simulation_capacity")
            data = {"destination_id": replica.identity["storage_id"], "checkpoint": snapshot["generation"],
                    "sequence": snapshot["sequence"], "events_digest": digest(canonical(expected["events"]))}
            result = _step(state, self.epoch, "activate", data)
            self.store.append({"simulation": 1, "epoch": self.epoch, "action": "activate", "data": data, "result": result})
            _require(_replay(self.store.snapshot()) == state, "integrity_error")
            self.epoch = result["epoch"]
            return result


def run_demo(target: Path) -> dict:
    """Retain synthetic D03/D05/D06/I17 traces plus exact main and node hashes."""
    root = new_root(target)
    sim = Simulator.create(root / "authority")
    a = sim.submit("alpha", "A", "1", {"text": "synthetic A"})
    b = sim.submit("alpha", "B", "1", {"text": "synthetic deferred B"})
    other = sim.submit("beta", "D", "1", {"text": "synthetic disputed D"})
    choices = {c["candidate_id"]: sim.review(c["candidate_id"], decision)["review_id"]
               for c, decision in ((a, "accepted"), (b, "deferred"), (other, "disputed"))}
    mixed = sim.integrate("mixed", choices)
    c = sim.submit("alpha", "C", "1", {"text": "synthetic C after B"})
    selection = {c["candidate_id"]: sim.review(c["candidate_id"], "accepted")["review_id"]}
    stale = sim.review(b["candidate_id"], "accepted")["review_id"]
    sim.begin("later-c", selection)
    sim.store.fault = lambda stage: "lost" if stage == "ack" else None
    errors = {}

    def blocked(label, code, fn):
        try:
            fn()
        except KBError as exc:
            _require(exc.code == code, "demo_failed")
            errors[label] = exc.code
        else:
            raise KBError("demo_failed")

    blocked("lost_receipt", "execution_unknown", lambda: sim.finish("later-c"))
    sim = Simulator(Store(root / "authority"))
    reconciled = sim.reconcile("later-c")
    duplicate = sim.integrate("later-c", selection)
    blocked("stale_review", "stale_review", lambda: sim.begin("stale", {b["candidate_id"]: stale}))
    pending = sim.submit("beta", "tail", "1", {"text": "synthetic in-flight tail"})
    sim.begin("tail", {pending["candidate_id"]: sim.review(pending["candidate_id"], "accepted")["review_id"]})
    sim.copy_to(root / "initial-copy")
    old = Simulator(Store(root / "authority"))
    sim.close_intake()
    sim.unknown("tail")
    blocked("unknown_blocks_seal", "operations_unresolved", sim.seal)
    blocked("unknown_blocks_activation", "migration_unfinished", lambda: sim.activate(root / "initial-copy"))
    sim.resolve("tail", apply=True)
    sim.seal()
    blocked("initial_copy_stale", "checkpoint_mismatch", lambda: sim.activate(root / "initial-copy"))
    final = sim.copy_to(root / "final-copy")
    sim.activate(root / "final-copy")
    blocked("old_epoch", "stale_epoch", lambda: old.finish("tail"))
    state = sim.state()
    report = {"mode": "offline-synthetic", "root": str(root), "epoch": state["epoch"],
              "candidates": {name: value for name, value in (("A", a), ("B", b), ("C", c), ("D", other), ("tail", pending))},
              "mixed": mixed, "reconciled": reconciled, "duplicate": duplicate, "errors": errors,
              "main_head": state["main_head"], "main_lineage": state["main"], "final_checkpoint": final}
    write_new(root, "demo-result.json", canonical(report))
    return report
