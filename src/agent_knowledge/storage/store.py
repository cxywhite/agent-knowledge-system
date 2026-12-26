"""Immutable objects, transaction manifests and a validated commit chain."""
from __future__ import annotations

from contextlib import contextmanager
import copy
import os
import stat
from pathlib import Path
import threading
import time
import uuid

from agent_knowledge.storage.safeio import KBError, canonical, digest, new_root, read_bytes, read_json, safe_path, write_new, check_local

ZERO = "0" * 64
DEFAULT_BYTE_LIMIT = 256 * 1024 * 1024
DEFAULT_FILE_LIMIT = 30000
MAX_BATCH = 1000


def _windows_read_lock(stream, deadline):
    """Share byte zero with readers. CRT locking uses an exclusive lock even for LK_NBRLCK."""
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class Overlapped(ctypes.Structure):
        _fields_ = [("internal", ctypes.c_size_t), ("high", ctypes.c_size_t),
                    ("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD),
                    ("event", wintypes.HANDLE)]

    lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
    lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                     wintypes.DWORD, ctypes.POINTER(Overlapped)]
    lock.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(stream.fileno())
    # LOCKFILE_FAIL_IMMEDIATELY without LOCKFILE_EXCLUSIVE_LOCK. Same range as the writer.
    while not lock(handle, 1, 0, 1, 0, ctypes.byref(Overlapped())):
        error = ctypes.get_last_error()
        if error != 33:  # ERROR_LOCK_VIOLATION
            raise KBError("lock_access_denied" if error == 5 else "lock_unavailable")
        if time.monotonic() >= deadline:
            raise KBError("writer_busy")
        time.sleep(0.02)


def physical_identity(root: Path) -> dict:
    info = check_local(root).stat()
    return {"path_digest": digest(str(root.absolute()).casefold().encode()),
            "device": info.st_dev, "inode": info.st_ino}


class Store:
    @classmethod
    def create(cls, root: Path, owner="owner", project="demo", byte_limit=DEFAULT_BYTE_LIMIT,
               file_limit=DEFAULT_FILE_LIMIT):
        from agent_knowledge.records.model import logical_name
        logical_name(owner); logical_name(project)
        if type(byte_limit) is not int or byte_limit < 16384 or type(file_limit) is not int or file_limit < 20:
            raise KBError("invalid_budget")
        root = new_root(root)
        write_new(root, "identity.json", canonical({"format": 1, "storage_id": str(uuid.uuid4()),
                  "physical": physical_identity(root), "mode": "local", "network_enabled": False}))
        policy = {"format": 1, "revision": "initial", "owner": owner,
                  "byte_limit": byte_limit, "file_limit": file_limit, "entry_limit": 10000,
                  "profiles": {owner: {"projects": [project], "spaces": ["personal"],
                    "read_shared": True, "write": True, "feedback": True, "export": True,
                    "models": ["local"], "active": True}}}
        write_new(root, "policy.json", canonical(policy))
        write_new(root, "writer.lock", b"0")
        write_new(root, "ready.json", canonical({"identity_digest": digest(read_bytes(root, "identity.json")),
                  "policy_digest": digest(canonical(policy))}))
        return cls(root)

    def __init__(self, root: Path, fault=None, *, read_only=False):
        if type(read_only) is not bool:
            raise KBError("invalid_access_mode")
        self._read_only = read_only
        self.root = check_local(Path(root))
        self.identity = read_json(self.root, "identity.json", 16384)
        self.initial_policy = read_json(self.root, "policy.json", 65536)
        ready = read_json(self.root, "ready.json", 16384)
        if (self.identity.get("physical") != physical_identity(self.root)
                or self.identity.get("mode") != "local"
                or ready.get("identity_digest") != digest(read_bytes(self.root, "identity.json"))
                or ready.get("policy_digest") != digest(read_bytes(self.root, "policy.json"))):
            raise KBError("storage_identity_mismatch")
        self.fault = fault
        self._thread_lock = threading.RLock()
        self._held = False
        self._events = []
        self._files = {}
        self._invalid = set()
        self._object_cache = {}
        self._dependencies = {}
        self._usage = None

    @property
    def read_only(self):
        return self._read_only

    def _require_writable(self):
        if self._read_only:
            raise KBError("read_only_storage")

    def _verify_identity(self):
        if self.identity["physical"] != physical_identity(self.root):
            raise KBError("storage_identity_mismatch")

    @contextmanager
    def locked(self):
        with self._thread_lock:
            if self._held:
                raise KBError("writer_reentry")
            self._verify_identity()
            try:
                handle = safe_path(self.root, "writer.lock").open("rb" if self._read_only else "r+b")
            except PermissionError:
                raise KBError("lock_access_denied") from None
            except OSError:
                raise KBError("lock_unavailable") from None
            with handle as stream:
                if os.name == "nt":
                    import msvcrt
                    deadline = time.monotonic() + 10
                    if self._read_only:
                        _windows_read_lock(stream, deadline)
                    else:
                        while True:
                            try:
                                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                                break
                            except OSError:
                                if time.monotonic() >= deadline:
                                    raise KBError("writer_busy") from None
                                time.sleep(0.02)
                else:
                    import fcntl
                    deadline = time.monotonic() + 10
                    mode = fcntl.LOCK_SH if self._read_only else fcntl.LOCK_EX
                    while True:
                        try:
                            fcntl.flock(stream.fileno(), mode | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                raise KBError("writer_busy") from None
                            time.sleep(0.02)
                self._held = True
                self._usage = None
                try:
                    yield
                finally:
                    self._held = False
                    if os.name == "nt":
                        stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def stats(self):
        self._verify_identity()
        total = count = 0
        for directory, dirs, files in os.walk(self.root, followlinks=False):
            for name in dirs:
                check_local(Path(directory) / name)
            for name in files:
                path = check_local(Path(directory) / name)
                total += path.stat().st_size; count += 1
        return {"bytes": total, "files": count}

    def reserve(self, size, files):
        self._require_writable()
        if not self._held:
            raise KBError("writer_lock_required")
        usage = self.stats()
        policy = self.initial_policy
        if (usage["bytes"] + size + 8192 > policy["byte_limit"]
                or usage["files"] + files + 3 > policy["file_limit"]):
            raise KBError("capacity_blocked", "request not acknowledged")

    def _write(self, relative, data, stage):
        self._require_writable()
        # Injection is only available to in-process synthetic test code.
        if self.fault:
            action = self.fault(stage)
            if action == "short":
                write_new(self.root, relative, data[:max(1, len(data) // 2)])
                raise KBError("injected_short_write")
            if action == "flush":
                raise KBError("injected_flush_failure")
        return write_new(self.root, relative, data)

    def _object(self, data: bytes):
        self._require_writable()
        sha = digest(data)
        for ref in self._object_cache.get(sha, []):
            if read_bytes(self.root, ref["path"], ref["size"] + 1) == data:
                return ref
        relative = f"objects/{sha}-{uuid.uuid4().hex[:24]}.bin"
        self._write(relative, data, "object")
        ref = {"path": relative, "sha256": sha, "size": len(data)}
        self._object_cache.setdefault(sha, []).append(ref)
        return ref

    def get_object(self, ref):
        if (not isinstance(ref, dict) or set(ref) != {"path", "sha256", "size"}
                or type(ref["size"]) is not int or not 0 <= ref["size"] <= 16 * 1024 * 1024
                or not ref["path"].startswith("objects/")):
            raise KBError("integrity_error", "invalid object reference")
        try:
            data = read_bytes(self.root, ref["path"], ref["size"] + 1)
        except KBError:
            raise KBError("integrity_error", "committed object unavailable") from None
        if len(data) != ref["size"] or digest(data) != ref["sha256"]:
            raise KBError("integrity_error", "committed object mismatch")
        self._remember_dependency(ref)
        self._object_cache.setdefault(ref["sha256"], [])
        if ref not in self._object_cache[ref["sha256"]]:
            self._object_cache[ref["sha256"]].append(ref)
        return data

    def snapshot(self):
        # Readers share the writer lock. A marker still being streamed to its
        # newly created file cannot be mistaken for a retained torn marker.
        with self._thread_lock:
            if self._held:
                return self._snapshot_locked()
            with self.locked():
                return self._snapshot_locked()

    def _remember_dependency(self, ref):
        info = safe_path(self.root, ref["path"]).stat()
        self._dependencies[ref["path"]] = (dict(ref), (info.st_size, info.st_mtime_ns, info.st_ino))

    def _verify_dependencies(self, full=False):
        # Validate each shared parent once under the lock, then each leaf. This
        # avoids repeating every ancestor lookup for every immutable object.
        for directory in {str((self.root / relative).parent) for relative in self._dependencies}:
            check_local(Path(directory))
        for relative, (ref, expected) in list(self._dependencies.items()):
            try:
                info = (self.root / relative).lstat()
            except OSError:
                raise KBError("integrity_error", "committed dependency unavailable") from None
            current = (info.st_size, info.st_mtime_ns, info.st_ino)
            if (current != expected or not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_nlink > 1):
                raise KBError("integrity_error", "committed dependency changed")
            if full:
                with (self.root / relative).open("rb") as stream:
                    data = stream.read(ref["size"] + 1)
                if len(data) != ref["size"] or digest(data) != ref["sha256"]:
                    raise KBError("integrity_error", "committed dependency mismatch")

    def _snapshot_locked(self):
        self._verify_identity()
        self._verify_dependencies()
        directory = safe_path(self.root, "commits")
        signatures = {}
        if directory.exists():
            for path in directory.iterdir():
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_nlink > 1:
                    raise KBError("unsafe_path")
                if path.is_file() and path.suffix == ".json":
                    signatures[path.name] = (info.st_size, info.st_mtime_ns)
        # Missing or changed previously observed files is an integrity failure,
        # never a reason to silently move the read head backwards.
        if any(signatures.get(name) != sig for name, sig in self._files.items()):
            raise KBError("integrity_error", "commit files changed")
        pending = []
        for name in sorted(set(signatures) - set(self._files)):
            try:
                wrapper = read_json(self.root, "commits/" + name, 16384)
                payload = wrapper["payload"]
                raw = canonical(payload)
                if wrapper["length"] != len(raw) or wrapper["digest"] != digest(raw):
                    raise ValueError()
                if set(payload) != {"format", "sequence", "previous", "manifest"} or payload["format"] != 1:
                    raise ValueError()
            except (KBError, KeyError, TypeError, ValueError):
                self._invalid.add(name)
                continue
            try:
                manifest_data = read_bytes(self.root, payload["manifest"]["path"], 16 * 1024 * 1024)
                if (digest(manifest_data) != payload["manifest"]["sha256"]
                        or len(manifest_data) != payload["manifest"]["size"]):
                    raise ValueError()
                self._remember_dependency(payload["manifest"])
                import json
                manifest = json.loads(manifest_data)
                if manifest["previous"] != payload["previous"] or manifest["sequence"] != payload["sequence"]:
                    raise ValueError()
                event = json.loads(self.get_object(manifest["event"]))
                for ref in manifest.get("objects", {}).values():
                    self.get_object(ref)
                event["_objects"] = manifest.get("objects", {})
                pending.append({"event": event, "commit": wrapper["digest"],
                                "sequence": payload["sequence"], "previous": payload["previous"]})
            except (KBError, KeyError, TypeError, ValueError):
                raise KBError("integrity_error", "committed transaction is incomplete") from None
        head = self._events[-1]["commit"] if self._events else ZERO
        sequence = len(self._events)
        for row in sorted(pending, key=lambda r: r["sequence"]):
            if row["sequence"] != sequence + 1 or row["previous"] != head:
                raise KBError("integrity_error", "nonlinear commit chain")
            self._events.append(row); sequence += 1; head = row["commit"]
        self._files = signatures
        return {"generation": head, "sequence": sequence,
                "events": copy.deepcopy(self._events), "incomplete": sorted(self._invalid)}

    def append(self, event, objects=None):
        self._require_writable()
        if not self._held:
            raise KBError("writer_lock_required")
        if "_objects" in event:
            raise KBError("reserved_field")
        snapshot = self.snapshot()
        objects = objects or {}
        if (not isinstance(objects, dict) or len(objects) > MAX_BATCH
                or any(not isinstance(name, str) or len(name) > 64 or not name.isascii() for name in objects)):
            raise KBError("invalid_object_names")
        data = canonical(event)
        if len(data) > 8 * 1024 * 1024 or any(len(v) > 8 * 1024 * 1024 for v in objects.values()):
            raise KBError("size_limit")
        seq = snapshot["sequence"] + 1
        def planned_ref(content):
            sha = digest(content)
            return {"path": f"objects/{sha}-{'0' * 24}.bin", "sha256": sha, "size": len(content)}
        planned_manifest = canonical({"format": 1, "sequence": seq, "previous": snapshot["generation"],
            "event": planned_ref(data), "objects": {name: planned_ref(content) for name, content in objects.items()}})
        planned_payload = {"format": 1, "sequence": seq, "previous": snapshot["generation"],
            "manifest": {"path": f"manifests/{seq:012d}-{'0' * 32}.json", "size": len(planned_manifest), "sha256": digest(planned_manifest)}}
        planned_marker = canonical({"payload": planned_payload, "length": len(canonical(planned_payload)), "digest": digest(canonical(planned_payload))})
        self.reserve(len(data) + sum(map(len, objects.values())) + len(planned_manifest) + len(planned_marker), 3 + len(objects))
        refs = {name: self._object(content) for name, content in objects.items()}
        event_ref = self._object(data)
        manifest = canonical({"format": 1, "sequence": seq, "previous": snapshot["generation"],
                              "event": event_ref, "objects": refs})
        manifest_path = f"manifests/{seq:012d}-{uuid.uuid4().hex}.json"
        self._write(manifest_path, manifest, "manifest")
        payload = {"format": 1, "sequence": seq, "previous": snapshot["generation"],
                   "manifest": {"path": manifest_path, "size": len(manifest), "sha256": digest(manifest)}}
        marker = canonical({"payload": payload, "length": len(canonical(payload)), "digest": digest(canonical(payload))})
        self._write(f"commits/{seq:012d}-{uuid.uuid4().hex}.json", marker, "marker")
        result = self.snapshot()
        # Durable acknowledgement is only issued after all committed required
        # dependencies have been checked against their recorded bytes.
        self._verify_dependencies(full=True)
        if self.fault and self.fault("ack") == "lost":
            raise KBError("execution_unknown", "query original request before retry")
        return {"generation": result["generation"], "sequence": result["sequence"]}
