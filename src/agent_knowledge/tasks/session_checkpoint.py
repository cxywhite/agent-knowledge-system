"""Single-writer checkpoint fixture for retained synthetic tests only.

One numbered input produces one delta, including skips. The numeric binding
stands for a complete synthetic session/branch/task. Keep the highest confirmed
Position outside the fixture to detect a lost suffix.
"""
from dataclasses import asdict, dataclass, replace
import errno
import json
from pathlib import Path
import re

from agent_knowledge.storage.safeio import (
    KBError, canonical, check_local, digest, new_root, read_bytes, write_new,
)
from agent_knowledge.usage.contract import require, sha

_LOCAL = Path(__file__).resolve().parents[3] / ".local"
_CHANGES = ("overlap-20", "overlap-25", "offline-only", "skipped")


def _number(value, minimum=1):
    return type(value) is int and minimum <= value < 2**31


@dataclass(frozen=True)
class Delta:
    sequence: int
    event_id: int
    change: str

    def __post_init__(self):
        require(_number(self.sequence) and _number(self.event_id) and
                type(self.change) is str and self.change in _CHANGES, "invalid_delta")


@dataclass(frozen=True)
class Position:
    sequence: int
    checksum: str

    def __post_init__(self):
        require(_number(self.sequence, 0), "invalid_position")
        sha(self.checksum)


@dataclass(frozen=True)
class Recovery:
    """Only a clean result can advance the external position."""
    events: tuple[Delta, ...]
    positions: tuple[Position, ...]  # Index zero commits the binding and generation.
    issue: str | None = None

    @property
    def head(self):
        return self.positions[-1]


def _write(root, name, data):
    try:
        write_new(root, name, data)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise KBError("disk_full") from exc
        raise


def _record(root, name):
    data = read_bytes(root, name, 1024)
    require(data.endswith(b"\n"), "torn_record")
    return data


def _decode(data):
    try:
        event = Delta(**json.loads(data))
    except (ValueError, TypeError, RecursionError):
        raise KBError("invalid_delta") from None
    require(data == canonical(asdict(event)) + b"\n", "invalid_delta")
    return event


def _marker(previous, data):
    return canonical({"sequence": previous.sequence + 1, "previous": previous.checksum,
                      "delta": digest(data)}) + b"\n"


@dataclass(frozen=True)
class SyntheticCheckpoints:
    root: Path
    binding: int
    generation: int

    def __post_init__(self):
        require(self.root.parent.parent == _LOCAL and
                re.fullmatch(r"session-checkpoint-[0-9a-f]{32}", self.root.parent.name) and
                re.fullmatch(r"case-[0-9]{1,6}", self.root.name), "unsafe_fixture")
        require(_number(self.binding) and _number(self.generation), "invalid_binding")

    def _header(self):
        return canonical({"schema": "synthetic-checkpoint/1", "binding": self.binding,
                          "generation": self.generation}) + b"\n"

    def create(self) -> Position:
        header = self._header()
        _write(new_root(self.root), "binding.json", header)
        return Position(0, digest(header))

    def _scan(self, known: Position) -> Recovery:
        require(type(known) is Position, "position_required")
        header = _record(self.root, "binding.json")
        require(header == self._header(), "binding_mismatch")
        files = {p.name for p in check_local(self.root).iterdir()} - {"binding.json"}
        positions = [Position(0, digest(header))]
        events = []
        seen = set()
        issue = None
        while files:
            seq = len(positions)
            delta, commit = f"{seq}.delta", f"{seq}.commit"
            try:
                require(delta in files, "sequence_gap")
                data = _record(self.root, delta)
                event = _decode(data)
                require(event.sequence == seq, "sequence_gap")
                require(event.event_id not in seen, "id_conflict")
                require(commit in files, "uncommitted_delta")
                marker = _record(self.root, commit)
                require(marker == _marker(positions[-1], data), "chain_mismatch")
            except KBError as exc:
                issue = exc.code
                break
            events.append(event)
            seen.add(event.event_id)
            positions.append(Position(seq, digest(marker)))
            files.difference_update((delta, commit))

        if known.sequence >= len(positions):
            issue = issue or "stale_tail"
        else:
            require(positions[known.sequence] == known, "history_mismatch")
        return Recovery(tuple(events), tuple(positions), issue)

    def recover(self, known: Position, *, received: int) -> Recovery:
        """Compare the verified prefix with the host's latest input as well."""
        require(_number(received, 0), "invalid_received")
        result = self._scan(known)
        if result.issue or result.head.sequence == received:
            return result
        issue = "missing_input" if received > result.head.sequence else "host_behind"
        return replace(result, issue=issue)

    def append(self, event: Delta, *, known: Position) -> Position:
        """Retries return the original receipt, which may precede the head."""
        require(type(event) is Delta, "invalid_delta")
        state = self._scan(known)
        if state.issue:
            raise KBError(state.issue)
        for old in state.events:
            if old.event_id == event.event_id:
                require(old == event, "id_conflict")
                return state.positions[old.sequence]
        require(known == state.head, "stale_writer")
        require(event.sequence == known.sequence + 1, "sequence_gap")
        data = canonical(asdict(event)) + b"\n"
        marker = _marker(known, data)
        # Each exclusive creation is synced and read back before the next step.
        _write(self.root, f"{event.sequence}.delta", data)
        _write(self.root, f"{event.sequence}.commit", marker)
        return Position(event.sequence, digest(marker))
