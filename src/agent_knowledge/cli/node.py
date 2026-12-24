"""Node-local owner commands and a separate, immutable shared catalog."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from agent_knowledge.search.agent import run
from agent_knowledge.search.shared import lookup_shared
from agent_knowledge.storage.safeio import KBError, canonical, check_local, digest, read_bytes


def require(condition):
    if not condition:
        raise KBError("invalid_node_release")


def stream_hash(path, limit):
    """Hash only a named regular file. Check identity and bound actual reads."""
    path = check_local(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode) and before.st_size <= limit)
    h = hashlib.sha256()
    count = 0
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        require(os.path.samestat(before, opened) and opened.st_nlink == 1)
        while True:
            block = stream.read(8192)
            if not block:
                break
            count += len(block)
            require(count <= limit)
            h.update(block)
        end = os.fstat(stream.fileno())
    after = check_local(path).stat()
    require(os.path.samestat(before, after) and count == before.st_size == end.st_size == after.st_size
            and before.st_mtime_ns == end.st_mtime_ns == after.st_mtime_ns)
    return h.hexdigest()


def catalog(folder, expected):
    """The release pins the manifest. Never take a root or a pin from query JSON."""
    raw = read_bytes(folder, "catalog.json", 65536)
    require(digest(raw) == expected)
    table = json.loads(raw)
    require(canonical(table) == raw and type(table) is dict and 1 <= len(table) <= 64)
    pins, sections, aliases = {}, {}, {}
    for name, item in table.items():
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name) and type(item) is dict
                and set(item) == {"sha256", "aliases"})
        require(type(item["aliases"]) is list and len(item["aliases"]) <= 8
                and all(type(s) is str and 0 < len(s) <= 80 for s in item["aliases"]))
        data = read_bytes(folder, name + ".md", 16384)
        require(digest(data) == item["sha256"])
        lines = data.decode("utf-8").splitlines()
        require(2 <= len(lines) <= 24 and lines[0].startswith("# ") and all(lines))
        pins[name] = item["sha256"]
        aliases[name] = item["aliases"]
        sections[name] = list(range(2, len(lines) + 1))
    return dict(folder=folder, pins=pins, aliases=aliases, sections=sections)


def dispatch(args, raw, folder, pin, private):
    if args == ["shared"]:
        return canonical(lookup_shared(raw, **catalog(folder, pin))) + b"\n"
    if args == ["check"]:
        items = catalog(folder, pin)
        return canonical(dict(state="verified", catalog=pin, documents=len(items["pins"]),
                              network=False, auto_sync=False)) + b"\n"
    if args == ["local"]:
        return run(raw, root=private)
    if len(args) == 3 and args[0] == "selected":
        return run(b"", args[1:], root=private)
    if len(args) == 4 and args[0] in ("selected-page", "evidence"):
        require(re.fullmatch("[0-9]{1,8}", args[3]))
        return run(b"", args[1:3], root=private, page=(args[0], int(args[3])))
    raise KBError("invalid_query")


def main(pin):
    args = sys.argv[1:]
    try:
        require(sys.flags.isolated and sys.dont_write_bytecode)
        folder = check_local(Path(sys.argv[0]).absolute()).parent / "shared"
        private = Path.home() / ".agent-knowledge-system" / "private-v1"
        raw = sys.stdin.buffer.read(2049) if args in (["local"], ["shared"]) else b""
        wire = dispatch(args, raw, folder, pin, private)
        require(len(wire) <= 4096)
    except (KBError, RuntimeError, ValueError, KeyError, IndexError, TypeError, OSError):
        wire = b'{"state":"unavailable"}\n'
    sys.stdout.buffer.write(wire)
    return 0 if json.loads(wire).get("state") in {"verified", "review", "no_candidate", "clarify"} else 2
