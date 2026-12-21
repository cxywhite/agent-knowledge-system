"""Bounded local I/O. Persistent output is always an exclusive creation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat


class KBError(Exception):
    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail
        super().__init__(code + (": " + detail if detail else ""))


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_RESERVED = {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$"}
_RESERVED.update(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(10))


def check_relative(relative: str) -> tuple[str, ...]:
    if not isinstance(relative, str) or not relative or len(relative) > 220:
        raise KBError("unsafe_path")
    if "\\" in relative or ":" in relative or relative.startswith("/"):
        raise KBError("unsafe_path")
    parts = relative.split("/")
    for part in parts:
        if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", part)
                or part.endswith((".", " ")) or part.split(".")[0].upper() in _RESERVED):
            raise KBError("unsafe_path")
    return tuple(parts)


def check_local(path: Path, must_exist: bool = True) -> Path:
    path = Path(path).absolute()
    if str(path).startswith(("\\\\", "//")):
        raise KBError("unsupported_storage", "local filesystem required")
    for item in [*reversed(path.parents), path]:
        try:
            info = item.lstat()
        except FileNotFoundError:
            if must_exist and item == path:
                raise KBError("missing_path") from None
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise KBError("unsafe_path", "link or reparse point")
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise KBError("unsafe_path", "hardlinked file")
    return path


def safe_path(root: Path, relative: str) -> Path:
    root = check_local(Path(root))
    path = root.joinpath(*check_relative(relative))
    check_local(path, must_exist=False)
    if not path.is_relative_to(root):
        raise KBError("unsafe_path")
    return path


def new_root(path: Path) -> Path:
    path = check_local(Path(path), must_exist=False)
    if path == Path(path.anchor) or path.exists():
        raise KBError("target_exists")
    check_local(path.parent)
    if not path.parent.is_dir():
        raise KBError("unsafe_path")
    path.mkdir()
    return check_local(path)


def write_new(root: Path, relative: str, data: bytes) -> Path:
    path = safe_path(root, relative)
    if not isinstance(data, bytes):
        raise TypeError("bytes required")
    parent = Path(root).absolute()
    for part in check_relative(relative)[:-1]:
        parent = parent / part
        if not parent.exists():
            try:
                parent.mkdir()
            except FileExistsError:
                pass
        check_local(parent)
        if not parent.is_dir():
            raise KBError("unsafe_path")
    check_local(path, must_exist=False)
    try:
        with path.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise KBError("target_exists") from None
    if read_bytes(root, relative, max_bytes=len(data) + 1) != data:
        raise KBError("integrity_error", "write readback mismatch")
    # POSIX directory fsync adds directory-entry durability. Windows readback and
    # FlushFileBuffers via fsync are tested; abrupt power-loss is a separate test.
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return path


def read_bytes(root: Path, relative: str, max_bytes: int = 16 * 1024 * 1024) -> bytes:
    path = safe_path(root, relative)
    if not path.is_file():
        raise KBError("missing_object")
    if path.stat().st_size > max_bytes:
        raise KBError("size_limit")
    with path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise KBError("size_limit")
    return data


def read_json(root: Path, relative: str, max_bytes: int = 16 * 1024 * 1024):
    try:
        return json.loads(read_bytes(root, relative, max_bytes).decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise KBError("invalid_json") from None


def inventory(root: Path) -> list[dict]:
    root = check_local(root)
    result = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs:
            check_local(Path(directory) / name)
        for name in files:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            data = read_bytes(root, relative, 256 * 1024 * 1024)
            result.append({"path": relative, "size": len(data), "sha256": digest(data)})
    return sorted(result, key=lambda row: row["path"])
