"""Experimental, session-local reuse of already authorized text. No store access."""
from collections import OrderedDict
from dataclasses import dataclass, field
from hashlib import sha256
import re

from agent_knowledge.storage.safeio import canonical


@dataclass(frozen=True, slots=True)
class Visible:
    """Caller must check policy, current head and visibility on EVERY use.

    snapshot binds authority, reader, scope, policy and view version. It is
    a digest, never a credential. Include all conditions in the source view.
    Do not carry a Visible across requests or use it as proof of access.
    """
    snapshot: str
    source: str
    revision: str
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Projection:
    tag: str
    body: bytes = field(repr=False)
    hit: bool
    retained: bool


class HotCache:
    """One serial session, no shared state or lookup by tag.

    Both limits apply to retained entries. Byte accounting covers binary
    keys and UTF-8 values, excluding Python overhead and transient inputs.
    A hit reuses identical bytes only, never a prior answer or permission.
    """

    def __init__(self, *, entries: int, byte_limit: int):
        if any(type(n) is not int or n <= 0 for n in (entries, byte_limit)):
            raise ValueError("positive cache limits required")
        self._limit = entries
        self._budget = byte_limit
        self._items: OrderedDict[bytes, bytes] = OrderedDict()
        self._size = 0

    def __len__(self):
        return len(self._items)

    @property
    def retained_bytes(self):
        return self._size

    def project(self, current: Visible) -> Projection:
        if type(current) is not Visible:
            raise TypeError("current visible projection required")
        if (any(type(s) is not str or not s.strip() for s in
                (current.snapshot, current.source, current.revision, current.text))
                or not re.fullmatch("[0-9a-f]{64}", current.snapshot)):
            raise ValueError("incomplete visibility context")
        body = current.text.encode("utf-8")
        key = sha256(canonical(["hot/1", current.snapshot, current.source,
                                current.revision, sha256(body).hexdigest()])).digest()
        cached = self._items.get(key)
        if cached is not None:
            if cached != body:
                raise ValueError("inconsistent projection")
            self._items.move_to_end(key)
            return Projection(key.hex(), cached, True, True)

        size = len(key) + len(body)
        if size > self._budget:
            return Projection(key.hex(), body, False, False)
        while len(self._items) >= self._limit or self._size + size > self._budget:
            old_key, old_body = self._items.popitem(last=False)
            self._size -= len(old_key) + len(old_body)
        self._items[key] = body
        self._size += size
        return Projection(key.hex(), body, False, True)
