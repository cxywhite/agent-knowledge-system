"""Offline byte accounting only. No transport, authorization or persistent state.

Use a fresh pair per reader/session, immutable visibility snapshot and view
format. Both sides already know the authorized source and revision for each
independent frame. One ordered, lossless pass with identical limits, starting
empty. Never concatenate frames, mix binary data or resume one side alone.
On any gap, reordering, policy change or error abandon both states. A rank
is neither a stable identifier nor an integrity check for a broken session.
"""
from collections import OrderedDict
from hashlib import sha256
from itertools import islice
import re

from agent_knowledge.search.hot_cache import Visible
from agent_knowledge.storage.safeio import canonical


# FF cannot start valid UTF-8. The outer frame supplies the length.
REF = b"\xff"


class ReusePolicy:
    """One side of the experiment. No identifier table or tag on literal frames.

    Retained size counts the 32-byte local digest and body as in HotCache.
    Linear rank lookup only on hits, bounded by the configured entry limit.
    The caller independently checks current access and immutable revision.
    """

    def __init__(self, *, side, snapshot, entries, byte_limit):
        if side not in ("sender", "receiver"):
            raise ValueError("unknown side")
        if type(snapshot) is not str or not re.fullmatch("[0-9a-f]{64}", snapshot):
            raise ValueError("invalid visibility snapshot")
        if any(type(n) is not int or n < 1 for n in (entries, byte_limit)) or entries > 65536:
            raise ValueError("invalid cache bounds")
        self._side = side
        self._snapshot = snapshot
        self._limit = entries
        self._budget = byte_limit
        self._items: OrderedDict[bytes, bytes] = OrderedDict()
        self._size = 0

    @property
    def retained_bytes(self):
        return self._size

    def __len__(self):
        return len(self._items)

    def same_state(self, peer):
        """Offline check only. OrderedDict equality checks recency order too."""
        return (self._side != peer._side and self._snapshot == peer._snapshot
                and self._limit == peer._limit and self._budget == peer._budget
                and self._size == peer._size and self._items == peer._items)

    def _check(self, side, snapshot, source, revision):
        if (side != self._side or snapshot != self._snapshot
                or any(type(s) is not str or not s.strip() for s in (snapshot, source, revision))):
            raise ValueError("wrong side or visibility context")

    def _key(self, source, revision, body):
        return sha256(canonical(["reuse/1", self._snapshot, source, revision,
                                 sha256(body).hexdigest()])).digest()

    def _remember(self, key, body):
        if key in self._items:
            if self._items[key] != body:
                raise ValueError("inconsistent projection")
            self._items.move_to_end(key)
            return
        size = len(key) + len(body)
        if size > self._budget:
            return
        while len(self._items) >= self._limit or self._size + size > self._budget:
            old, value = self._items.popitem(last=False)
            self._size -= len(old) + len(value)
        self._items[key] = body
        self._size += size

    def encode(self, current: Visible) -> bytes:
        if type(current) is not Visible or type(current.text) is not str or not current.text.strip():
            raise ValueError("current visible text required")
        self._check("sender", current.snapshot, current.source, current.revision)
        body = current.text.encode("utf-8")
        key = self._key(current.source, current.revision, body)
        frame = body
        if key in self._items:
            rank = next(i for i, k in enumerate(reversed(self._items)) if k == key)
            short = REF + rank.to_bytes(1 if rank < 256 else 2, "big")
            if len(short) < len(body):
                frame = short
        self._remember(key, body)
        return frame

    def decode(self, frame: bytes, *, snapshot: str, source: str, revision: str) -> bytes:
        """Resolve against independent scope metadata, without the source body."""
        self._check("receiver", snapshot, source, revision)
        if type(frame) is not bytes or not frame:
            raise ValueError("independent frame required")
        if frame.startswith(REF):
            if len(frame) not in (2, 3) or (len(frame) == 3 and frame[1] == 0):
                raise ValueError("invalid reference size")
            rank = int.from_bytes(frame[1:], "big")
            if rank >= len(self._items):
                raise ValueError("unknown rank")
            key = next(islice(reversed(self._items), rank, None))
            body = self._items[key]
            if self._key(source, revision, body) != key or len(frame) >= len(body):
                raise ValueError("reference context mismatch")
        else:
            if not frame.decode("utf-8").strip():
                raise ValueError("missing projection")
            body = frame
            key = self._key(source, revision, body)
        self._remember(key, body)
        return body
