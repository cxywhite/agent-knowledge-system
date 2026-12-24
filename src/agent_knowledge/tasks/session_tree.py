"""Isolated synthetic session branches. No tools, transcripts, model or store.

A trusted single-writer harness supplies the current host view on every call.
Integers are opaque fixture handles, never live session or operation identifiers.
The source cursor counts input frames, including explicit empty frames. Each
delta has the stable identity (binding, frame number, position in the tuple).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.tasks.session_window import Window
from agent_knowledge.usage.contract import require


@dataclass(frozen=True)
class Binding:
    owner: int
    node: int
    project: int
    session: int
    branch: int
    task: int
    recipient: int
    epoch: int
    parent_epoch: int
    client: str
    purpose: str = "synthetic-recovery"


@dataclass(frozen=True)
class Host:
    binding: Binding
    latest: int | None
    applied: int | None
    active: bool = False
    # Host projections include all current session-wide restrictions.
    restrictions: tuple[str, ...] | None = None
    # A gap in the host's own operation ledger also stops progress.
    pending: tuple[int, ...] | None = None
    # Independently confirmed (receipt, key, value) for this branch.
    verified: tuple[tuple[int, str, int], ...] = ()


@dataclass(frozen=True)
class Note:
    key: str
    value: int
    evidence: int = 0
    depends: tuple[tuple[str, int], ...] = ()
    replaces: int = 0


@dataclass(frozen=True)
class Frame:
    sequence: int
    notes: tuple[Note, ...] = ()
    end_turn: bool = False
    pressure: float | None = None


# Only these fixture fields can enter the simulator. No untrusted free text.
KINDS = {"group-a": "condition", "group-b": "condition", "overlap": "condition",
         "total": "verified", "adjust-layout": "todo", "offline": "restriction",
         "no-publish": "restriction", "cache-cause": "hypothesis",
         "latency-ms": "verified", "compare": "goal", "reuse": "decision"}
RESTRICTIONS = frozenset(k for k in KINDS if KINDS[k] == "restriction")
ORIGINS = {"verified": "receipt", "condition": "user", "restriction": "user",
           "decision": "user", "goal": "user", "todo": "agent", "hypothesis": "agent"}


def _number(n, low=0):
    return type(n) is int and low <= n <= 10**9


def _valid(note):
    if (type(note) is not Note or type(note.key) is not str or note.key not in KINDS
            or not _number(note.value) or not _number(note.evidence)
            or not _number(note.replaces) or type(note.depends) is not tuple
            or len(note.depends) > len(KINDS)):
        return False
    if note.key in RESTRICTIONS and (note.value != 1 or note.depends):
        return False  # reducing a restriction requires a fresh binding
    if (KINDS[note.key] == "verified") != (note.evidence > 0):
        return False
    keys = set()
    for ref in note.depends:
        if (type(ref) is not tuple or len(ref) != 2 or type(ref[0]) is not str
                or ref[0] not in KINDS or ref[0] in keys or ref[0] == note.key
                or not _number(ref[1], 1)):
            return False
        keys.add(ref[0])
    return note.key != "total" or keys == {"group-a", "group-b", "overlap"}


class SessionTree:
    """One task branch under one session. Pass only host-approved fixtures."""

    def __init__(self, binding, host, *, synthetic=False, dynamic=False, capacity=2048):
        require(synthetic is True and type(binding) is Binding and callable(host)
                and type(binding.client) is str and binding.client in ("codex", "dsh")
                and binding.purpose == "synthetic-recovery"
                and all(_number(v, 1) for k, v in vars(binding).items()
                        if k not in ("purpose", "client"))
                and _number(capacity, 1) and capacity <= 10000, "fixture_required")
        self._binding, self._host, self._capacity = binding, host, capacity
        self._window = Window(dynamic)
        self._latest = self._cursor = self._revision = 0
        self._prefix = ""
        self._changes = self._bytes = 0
        self._receipts = {}
        self._leaves = {}
        self._seen, self._waiting = {}, {}
        self._fault = None
        self._index = None
        self._stamp = None
        self._paused = False
        self._check()

    def _check(self):
        state = self._host()
        require(type(state) is Host and state.active is True
                and type(state.binding) is Binding and state.binding == self._binding
                and all(type(v) is type(vars(self._binding)[k]) for k, v in vars(state.binding).items()),
                "unavailable")
        if state.latest is not None:
            require(_number(state.latest) and state.latest >= self._latest, "stale_host")
            self._latest = state.latest
        require(state.applied is None or _number(state.applied), "invalid_host")
        require(state.restrictions is None or (type(state.restrictions) is tuple and
                len(state.restrictions) <= len(RESTRICTIONS) and
                all(type(k) is str and k in RESTRICTIONS for k in state.restrictions)), "invalid_host")
        require(state.pending is None or (type(state.pending) is tuple and
                len(state.pending) <= 64 and all(_number(v, 1) for v in state.pending)), "invalid_host")
        require(type(state.verified) is tuple and len(state.verified) <= self._capacity,
                "invalid_host")
        receipts = {}
        for item in state.verified:
            require(type(item) is tuple and len(item) == 3 and _number(item[0], 1)
                    and type(item[1]) is str and KINDS.get(item[1]) == "verified"
                    and _number(item[2]) and item[0] not in receipts, "invalid_receipt")
            receipts[item[0]] = item[1:]
        require(self._receipts.items() <= receipts.items(), "receipt_drift")
        self._receipts = receipts
        return state

    def _stop(self, reason):
        self._fault = reason
        self._stamp = None
        self._waiting.clear()
        return reason

    def ingest(self, frame):
        """Record immediately. The harness explicitly represents skipped inputs by ()."""
        state = self._check()
        require(not self._paused and not self._fault, "branch_stopped")
        if (type(frame) is not Frame or not _number(frame.sequence, 1) or state.latest is None
                or frame.sequence > state.latest or type(frame.notes) is not tuple
                or len(frame.notes) > len(KINDS) or not all(_valid(n) for n in frame.notes)
                or len({n.key for n in frame.notes}) != len(frame.notes)
                or type(frame.end_turn) is not bool or (frame.pressure is not None and
                (not frame.end_turn or type(frame.pressure) not in (int, float)
                 or not 0 <= frame.pressure <= 1))):
            return self._stop("coverage_unknown")
        if any(n.evidence and self._receipts.get(n.evidence) != (n.key, n.value)
               for n in frame.notes):
            return self._stop("missing_receipt")
        pos = frame.sequence
        tag = digest(canonical(asdict(frame)))
        if pos in self._seen:
            return "duplicate" if self._seen[pos] == tag else self._stop("collision")
        if len(self._seen) >= self._capacity:
            return self._stop("quota")
        self._seen[pos] = tag
        self._waiting[pos] = frame
        self._stamp = None
        while self._cursor + 1 in self._waiting:
            event = self._waiting.pop(self._cursor + 1)
            if not self._apply(event):
                return self._stop("review_required")
            self._cursor += 1
            self._prefix = digest(canonical([self._prefix, self._seen[self._cursor]]))
        return "gap" if self._waiting else "recorded"

    def _apply(self, event):
        leaves = self._leaves.copy()
        changed = []
        for note in event.notes:
            old = leaves.get(note.key)
            if old and (note.value, note.evidence, note.depends) == (
                    old[1].value, old[1].evidence, old[1].depends):
                continue
            if note.replaces != (old[0] if old else 0):
                return False
            if any(k not in leaves or leaves[k][0] != rev for k, rev in note.depends):
                return False
            if note.key == "total":
                a, b, overlap = (leaves[k][1].value for k in ("group-a", "group-b", "overlap"))
                if overlap > min(a, b) or a + b - overlap != note.value:
                    return False
            leaves[note.key] = (event.sequence, note)
            changed.append(note)
            # Invalidate transitive dependents before exposing a correction.
            while True:
                expired = {k for k, (_, item) in leaves.items()
                           if any(d not in leaves or leaves[d][0] != rev for d, rev in item.depends)}
                if not expired:
                    break
                if note.key in expired:
                    return False
                leaves = {k: v for k, v in leaves.items() if k not in expired}
        if changed:
            self._leaves = leaves
            self._index = None
            self._revision += len(changed)
            self._changes += len(changed)
            self._bytes += len(canonical([asdict(n) for n in changed]))
        if event.end_turn:
            if self._window.finish_turn(changes=self._changes, added_bytes=self._bytes,
                                        pressure=event.pressure):
                self._index = self._directory()
            self._changes = self._bytes = 0
        return True

    def _directory(self):
        rows = {}
        for key, (rev, _) in sorted(self._leaves.items()):
            rows.setdefault(KINDS[key], []).append((key, rev))
        return tuple((kind, tuple(refs)) for kind, refs in sorted(rows.items()))

    def _reason(self, state):
        if self._fault:
            return self._fault
        if self._paused:
            return "paused"
        if state.latest is None or state.latest != self._cursor or not self._cursor:
            return "gap"
        if state.restrictions is None or state.pending is None:
            return "unknown_control"
        if state.pending:
            return "reconcile_only"
        if state.applied != self._cursor:
            return "not_applied"
        return "covered"

    def inspect(self):
        """A stale or incomplete projection cannot be mistaken for recovered knowledge."""
        state = self._check()
        reason = self._reason(state)
        ready = reason in ("covered", "not_applied", "reconcile_only")
        return dict(cursor=self._cursor, latest=state.latest, applied=state.applied,
                    revision=self._revision, state=reason, interval=self._window.interval,
                    runs=self._window.runs, indexed=self._index is not None,
                    directory=(self._index or self._directory()) if ready else ())

    def read(self, key, revision):
        view = self.inspect()
        require(type(key) is str and _number(revision, 1) and any(
            (key, revision) in refs for _, refs in view["directory"]), "unavailable")
        note = self._leaves[key][1]
        return dict(kind=KINDS[key], source=ORIGINS[KINDS[key]], revision=revision,
                    **asdict(note))

    def checkpoint(self):
        """A process-local recovery mark. No persistence or operation replay."""
        state = self._check()
        self._stamp = self._mark(state)
        return self._stamp

    def _mark(self, state):
        return digest(canonical([asdict(state), self._cursor, self._revision,
                                 self._fault, self._paused, self._directory(), self._prefix]))

    def pause(self):
        self._check()
        self._paused = True
        return self.checkpoint()

    def resume(self):
        self._check()
        self._paused = False
        self._stamp = None

    def recover(self, *, budget=2048):
        """No hook is required. Missing host coverage suppresses old facts."""
        require(_number(budget, 256) and budget <= 2048, "invalid_budget")
        state = self._check()
        reason = self._reason(state)
        package = dict(state=reason, cursor=self._cursor, reference_only=True)
        if reason not in ("covered", "not_applied", "reconcile_only"):
            return package
        restrictions = sorted(set(state.restrictions) | RESTRICTIONS.intersection(self._leaves))
        package.update(restrictions=restrictions, pending=state.pending, leaves=[])
        if len(canonical(package)) > budget:
            return dict(state="read_controls_first", reference_only=True)
        priority = {"restriction": 0, "condition": 1, "goal": 2, "decision": 3,
                    "verified": 4, "todo": 5, "hypothesis": 6}
        for k in sorted(self._leaves, key=lambda key: (priority[KINDS[key]], key)):
            rev, n = self._leaves[k]
            item = dict(key=k, value=n.value, revision=rev, kind=KINDS[k],
                        source=ORIGINS[KINDS[k]], evidence=n.evidence)
            if len(canonical({**package, "leaves": package["leaves"] + [item]})) > budget:
                return dict(state="read_directory_first", reference_only=True,
                            restrictions=restrictions)
            package["leaves"].append(item)
        return package

    def review(self, stamp, *, action="offline"):
        """Recheck the host at every simulated step. Never issues tool grants."""
        state = self._check()
        reason = self._reason(state)
        if reason != "covered":
            return reason
        if type(stamp) is not str or stamp != self._stamp or stamp != self._mark(state):
            return "stale"
        restrictions = set(state.restrictions) | RESTRICTIONS.intersection(self._leaves)
        if (action not in ("offline", "network", "publish")
                or action != "offline" and "offline" in restrictions
                or action == "publish" and "no-publish" in restrictions):
            return "restricted"
        return "covered"

    def candidates(self, stamp, *, completed=False):
        """Only an explicit milestone may project the synthetic reusable lesson."""
        require(completed is True and self.review(stamp) == "covered", "not_ready")
        if "total" not in self._leaves:
            return ()
        # No task numbers, operational restrictions or incidental inputs.
        return (dict(claim_id="sample-union-rule", project_id="synthetic",
                     subject_key="two-sets", question_key="count-distinct",
                     conclusion="subtract-intersection-once",
                     conditions={"equals": {"measure": "cardinality"}},
                     source_ids=["synthetic-count-check"],
                     evidence_ids=["inclusion-exclusion-two-sets"],
                     valid_time={"start": None, "end": None}),)


class Session:
    """Trusted fixture registry for tasks under one session and branch."""

    def __init__(self, root, provider, *, synthetic=False, dynamic=False):
        require(type(root) is Binding and callable(provider) and synthetic is True
                and type(dynamic) is bool, "fixture_required")
        self._root = root
        self._provider = provider
        self._dynamic = dynamic
        self._tasks = {}

    def task(self, number=None):
        from dataclasses import replace

        if number is None:
            require(len(self._tasks) == 1, "clarify_task")
            number, = self._tasks
        require(_number(number, 1), "invalid_task")
        if number not in self._tasks:
            require(len(self._tasks) < 16, "task_quota")
            binding = replace(self._root, task=number)
            self._tasks[number] = SessionTree(binding, lambda: self._provider(number),
                                              synthetic=True, dynamic=self._dynamic)
        branch = self._tasks[number]
        branch._check()
        return branch
