"""Create a fixed local issue entry from reviewed source and executable identities."""
import hashlib
import io
import json
from pathlib import Path
import stat
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

MODULES = (
    "agent_knowledge/__init__.py", "agent_knowledge/storage/__init__.py",
    "agent_knowledge/storage/safeio.py", "agent_knowledge/integration/__init__.py",
    "agent_knowledge/integration/issue_contract.py", "agent_knowledge/integration/issue_service.py",
    "agent_knowledge/integration/issue_transport.py", "agent_knowledge/integration/issue_cli.py",
    "agent_knowledge/integration/issue_closure.py",
)

LAUNCH = '''"""Fixed local issue entry. No knowledge-store binding."""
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
    return st

def launch():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise ValueError()
    entry = Path(__file__).absolute()
    guard(entry)
    if entry != Path(@ENTRY@):
        raise ValueError()
    package = entry.parent / "issues.zip"
    if guard(package).st_size != @SIZE@ or hashlib.sha256(package.read_bytes()).hexdigest() != @SHA@:
        raise ValueError()
    sys.path.insert(0, str(package))
    from agent_knowledge.integration.issue_contract import describe
    if not Path(sys.modules[describe.__module__].__file__).is_relative_to(package):
        raise ValueError()
    if len(sys.argv) == 2:
        info = describe(sys.argv[1])
        if info is not None:
            info.update(release=@RELEASE@, package_sha256=@SHA@)
            print(json.dumps(info, ensure_ascii=True, separators=(",", ":")))
            return 0
    root = Path(@LEDGER@)
    st = guard(root)
    if not root.is_dir() or (st.st_dev, st.st_ino) != @IDENTITY@:
        raise ValueError()
    from agent_knowledge.integration.issue_cli import main
    if not Path(sys.modules[main.__module__].__file__).is_relative_to(package):
        raise ValueError()
    return main(sys.argv[1:], root, @BINARIES@)

if __name__ == "__main__":
    try:
        code = launch()
    except Exception:
        print('{"state":"installation_unavailable","next_action":"owner_check_same_entry"}')
        code = 2
    raise SystemExit(code)
'''

def build(src, target, binaries, expected, *, ledger=None):
    from agent_knowledge.storage.safeio import check_local, new_root, write_new, canonical
    src = check_local(Path(src))
    target = Path(target).absolute()
    if set(expected) != set(MODULES) or set(binaries) != {"git","gcm","curl"}:
        raise ValueError("invalid_manifest")
    from agent_knowledge.integration.issue_transport import checked_binary
    for spec in binaries.values():
        checked_binary(spec)
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name in sorted(MODULES):
            raw = check_local(src/name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != expected[name]:
                raise ValueError("source_changed")
            compile(raw,name,"exec")
            archive.writestr(ZipInfo(name),raw,compress_type=ZIP_DEFLATED)
    raw = data.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    release = "issue-v1-" + sha[:12]
    target = new_root(target)
    ledger = new_root(target/"ledger") if ledger is None else check_local(Path(ledger))
    if not ledger.is_dir():
        raise ValueError("invalid_ledger")
    identity = ledger.stat()
    source = (LAUNCH.replace("@ENTRY@",repr(str(target/"issue.py"))).replace("@SIZE@",str(len(raw)))
              .replace("@SHA@",repr(sha)).replace("@RELEASE@",repr(release))
              .replace("@IDENTITY@",repr((identity.st_dev,identity.st_ino))).replace("@BINARIES@",repr(binaries))
              .replace("@LEDGER@",repr(str(ledger))))
    compile(source,"issue.py","exec")
    write_new(target,"issues.zip",raw)
    write_new(target,"issue.py",source.encode())
    result = dict(release=release,package_sha256=sha,entry_sha256=hashlib.sha256(source.encode()).hexdigest(),
                  modules=expected,executables=binaries)
    write_new(target,"release.json",canonical(result))
    return result
