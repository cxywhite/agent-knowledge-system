"""Build a new local daily package from an explicit, reviewed source manifest.

Trusted build step only. Reads the fixed store directory identity only. No database access.
The two generated programs share a sibling data/personal-kb installation.
"""
import io
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

LAUNCH = '''"""Generated local entry. Rebuild into a separate directory to upgrade."""
import hashlib
import json
from pathlib import Path
import stat
import sys


def guard(path):
    if str(path).startswith(("//", "\\\\\\\\")):
        raise ValueError()
    for part in (*reversed(path.parents), path):
        st = part.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024:
            raise ValueError()
    if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
        raise ValueError()


def launch():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise ValueError()
    entry = Path(__file__).absolute()
    guard(entry)
    if entry != Path(@LOCATION@):
        raise ValueError()
    package = entry.parent / "daily.zip"
    guard(package)
    if package.stat().st_size != @SIZE@ or hashlib.sha256(package.read_bytes()).hexdigest() != @SHA@:
        raise ValueError()
    sys.path.insert(0, str(package))
    from agent_knowledge.cli.catalog import describe
    if not Path(sys.modules[describe.__module__].__file__).is_relative_to(package):
        raise ValueError()
    info = describe(sys.argv[1:], @PROFILE@, @RELEASE@, @SHA@)
    if info is not None:
        print(json.dumps(info, ensure_ascii=True, separators=(",", ":")))
        return 0 if info["state"] in ("ready", "capabilities", "schema") else 2
    from agent_knowledge.cli.daily import main
    if not Path(sys.modules[main.__module__].__file__).is_relative_to(package):
        raise ValueError()
    root = entry.parent.parent / "data" / "personal-kb"
    guard(root)
    st = root.stat()
    if not root.is_dir() or (st.st_dev, st.st_ino) != @DIRECTORY@:
        raise ValueError()
    return main(root, @ROLE@, sys.argv[1:])


if __name__ == "__main__":
    try:
        code = launch()
    except Exception:
        print(json.dumps({"state": "unavailable"}))
        code = 2
    raise SystemExit(code)
'''


def build(src, target, manifest):
    """manifest maps agent_knowledge/...py to its reviewed SHA-256."""
    from agent_knowledge.storage.safeio import canonical, check_local, digest, new_root, write_new

    src = check_local(src)
    if not isinstance(manifest, dict) or not {"agent_knowledge/cli/daily.py", "agent_knowledge/cli/catalog.py"} <= manifest.keys():
        raise ValueError("invalid_manifest")
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, sha in sorted(manifest.items()):
            if not re.fullmatch(r"agent_knowledge/(?:[a-z_]+/)*[a-z_0-9]+\.py", name):
                raise ValueError("invalid_module")
            # Package names include __init__.py, outside the store object grammar.
            module = check_local(src / name)
            if not module.is_file() or module.stat().st_size > 512 * 1024:
                raise ValueError("invalid_module")
            with module.open("rb") as stream:
                content = stream.read(512 * 1024 + 1)
            if len(content) > 512 * 1024:
                raise ValueError("size_limit")
            if digest(content) != sha:
                raise ValueError("changed_module")
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    payload = buf.getvalue()
    with ZipFile(io.BytesIO(payload)) as archive:
        for name, sha in manifest.items():
            if digest(archive.read(name)) != sha:
                raise ValueError("corrupt_package")
    target = Path(target).absolute()
    root = check_local(target.parent / "data" / "personal-kb")
    if not root.is_dir() or not root.stat().st_ino:
        raise ValueError("invalid_binding")
    identity = root.stat()
    target = new_root(target)
    write_new(target, "daily.zip", payload)
    pins = {"daily.zip": digest(payload)}
    for filename, role in (("personal.py", "reader"), ("manage.py", "owner")):
        code = (LAUNCH.replace("@SIZE@", str(len(payload))).replace("@SHA@", repr(pins["daily.zip"]))
                .replace("@DIRECTORY@", repr((identity.st_dev, identity.st_ino)))
                .replace("@ROLE@", repr(role)).replace("@LOCATION@", repr(str(target / filename)))
                .replace("@PROFILE@", repr("owner" if role == "owner" else "basic-reader"))
                .replace("@RELEASE@", repr("daily-" + pins["daily.zip"][:12])))
        compile(code, filename, "exec")
        write_new(target, filename, code.encode())
        pins[filename] = digest(code.encode())
    receipt = {"format": "daily/2", "release": "daily-" + pins["daily.zip"][:12],
               "application": pins, "modules": manifest}
    write_new(target, "release.json", canonical(receipt))
    return receipt
