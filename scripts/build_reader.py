"""Create-only packaging of a reviewed read-only release plus a separate survey.

Run from a trusted build context, never from a reader request. Supply only the
reviewed module allowlist, a new target and its sibling data/personal-kb directory.
The store binding uses directory identity only. No account or content access.
"""
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


_ENTRY = '''"""Immutable local trial entry. All roles, paths and hashes are fixed."""
import sys
_timings = None
if @ROLE@ == "reader" and sys.argv[1:] == ["lookup-timing"]:
    from time import perf_counter_ns
    _timings = [("start", perf_counter_ns())]
import hashlib
import json
from pathlib import Path
import stat


def mark(stage):
    if _timings is not None:
        _timings.append((stage, perf_counter_ns()))


def guard(path):
    if str(path).startswith(("//", "\\\\\\\\")):
        raise ValueError()
    for part in (*reversed(path.parents), path):
        st = part.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024:
            raise ValueError()
    if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
        raise ValueError()
    return st


def launch():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise ValueError()
    entry = Path(__file__).absolute()
    guard(entry)
    if entry != Path(@ENTRY@):
        raise ValueError()
    mark("launcher_setup")
    package = entry.parent / "daily.zip"
    if guard(package).st_size != @SIZE@ or hashlib.sha256(package.read_bytes()).hexdigest() != @SHA@:
        raise ValueError()
    mark("package_verify")
    sys.path.insert(0, str(package))
    from agent_knowledge.cli.catalog import describe
    if not Path(sys.modules[describe.__module__].__file__).is_relative_to(package):
        raise ValueError()
    info = describe(sys.argv[1:], @PROFILE@, @RELEASE@, @SHA@)
    if info is not None:
        print(json.dumps(info, ensure_ascii=True, separators=(",", ":")))
        return 0 if info["state"] in ("ready", "capabilities", "schema") else 2
    mark("catalog_load")
    root = @ROOT@
    st = guard(root)
    if not root.is_dir() or (st.st_dev, st.st_ino) != @BINDING@:
        raise ValueError()
    mark("root_binding")
    from agent_knowledge.cli.daily_trial import main
    if not Path(sys.modules[main.__module__].__file__).is_relative_to(package):
        raise ValueError()
    mark("reader_load")
    return main(root, @ROLE@, sys.argv[1:], @RELEASE@, timings=_timings)


if __name__ == "__main__":
    try:
        code = launch()
    except Exception:
        print(json.dumps({"state": "unavailable"}))
        code = 2
    raise SystemExit(code)
'''


def build(src, target, manifest):
    from agent_knowledge.storage.safeio import canonical, check_local, digest, new_root, write_new

    src = check_local(src)
    # Validate the original components before normalizing a possible '..'.
    requested = check_local(Path(target), must_exist=False)
    target = check_local(requested.resolve(), must_exist=False)
    if (not re.fullmatch(r"local-daily-v[1-9][0-9]{0,5}", target.name)
            or type(manifest) is not dict or not {"agent_knowledge/cli/daily_trial.py", "agent_knowledge/cli/catalog.py"} <= manifest.keys()):
        raise ValueError("invalid_release")
    store = check_local(target.parent / "data" / "personal-kb")
    if not store.is_dir() or not store.stat().st_ino:
        raise ValueError("invalid_binding")
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, pin in sorted(manifest.items()):
            if not re.fullmatch(r"agent_knowledge/(?:[a-z_]+/)*[a-z_0-9]+\.py", name):
                raise ValueError("invalid_module")
            path = check_local(src / name)
            if not path.is_file() or path.stat().st_size > 512 * 1024:
                raise ValueError("invalid_module")
            content = path.read_bytes()
            if digest(content) != pin:
                raise ValueError("changed_module")
            compile(content, name, "exec")
            archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    payload = buf.getvalue()
    with ZipFile(BytesIO(payload)) as archive:
        for name, pin in manifest.items():
            if digest(archive.read(name)) != pin:
                raise ValueError("corrupt_package")
    release = target.name + "-" + digest(payload)[:12]
    new_root(target)
    cards = new_root(target / "cards")
    write_new(target, "daily.zip", payload)
    pins = {"daily.zip": digest(payload)}
    for name, role, folder, expr in (
        ("personal.py", "reader", store, 'entry.parent.parent / "data" / "personal-kb"'),
        ("feedback.py", "feedback", cards, 'entry.parent / "cards"'),
    ):
        st = folder.stat()
        code = (_ENTRY.replace("@ENTRY@", repr(str(target / name))).replace("@SIZE@", str(len(payload)))
                .replace("@SHA@", repr(pins["daily.zip"])).replace("@ROLE@", repr(role))
                .replace("@BINDING@", repr((st.st_dev, st.st_ino))).replace("@ROOT@", expr)
                .replace("@RELEASE@", repr(release))
                .replace("@PROFILE@", repr("trial-reader" if role == "reader" else "feedback")))
        compile(code, name, "exec")
        write_new(target, name, code.encode())
        pins[name] = digest(code.encode())
    receipt = dict(format="daily-reader/2", release=release, application=pins, modules=manifest)
    write_new(target, "release.json", canonical(receipt))
    return receipt
