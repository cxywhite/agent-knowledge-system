"""Observe real installed static commands without injecting data or failures."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys


def trace(entry, protected, arguments):
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use isolated non-optimized Python with bytecode disabled")
    if not arguments or arguments[0] not in ("version", "capabilities", "schema"):
        raise SystemExit("Only static inspection is supported")
    roots = [os.path.normcase(os.path.abspath(str(p))) for p in protected]
    counts = dict(bound_directory_operations=0, network_operations=0,
                  write_operations=0, child_processes=0)

    def bound(value):
        if not isinstance(value, (str, bytes, os.PathLike)):
            return
        path = os.path.normcase(os.path.abspath(os.fsdecode(value)))
        if any(path == root or path.startswith(root + os.sep) for root in roots):
            counts["bound_directory_operations"] += 1

    def audit(event, args):
        if event == "open":
            bound(args[0])
            mode = args[1]
            flags = args[2]
            if ((isinstance(mode, str) and any(x in mode for x in "wax+")) or
                    (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))):
                counts["write_operations"] += 1
        elif event in ("os.listdir", "os.scandir"):
            bound(args[0])
        elif event.startswith("socket."):
            counts["network_operations"] += 1
        elif event == "subprocess.Popen":
            counts["child_processes"] += 1
        elif event in ("os.mkdir", "os.rename", "os.replace", "os.remove",
                       "os.rmdir", "os.chmod", "os.truncate"):
            counts["write_operations"] += 1

    def profile(frame, event, arg):
        # Path stat/lstat have no standard audit event. Observe calls without
        # replacing their result, delaying them or changing filesystem access.
        if event == "call" and frame.f_code.co_name in ("stat", "lstat"):
            module = frame.f_globals.get("__name__", "")
            if module.startswith("pathlib"):
                bound(frame.f_locals.get("self"))

    capture = StringIO()
    sys.argv = [str(entry), *arguments]
    sys.addaudithook(audit)
    sys.setprofile(profile)
    code = 0
    try:
        with redirect_stdout(capture):
            try:
                runpy.run_path(str(entry), run_name="__main__")
            except SystemExit as exit_code:
                code = exit_code.code
    finally:
        sys.setprofile(None)
    raw = capture.getvalue()
    return dict(exit_code=code, response=json.loads(raw), observed=counts,
                response_bytes=len(raw.encode("utf-8")))


def inspect(entry, protected, arguments, expected_exit=0):
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", str(Path(__file__).absolute()),
        "--entry", str(entry), *[part for p in protected for part in ("--protected", str(p))],
        "--", *arguments], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("static observation failed")
    observation = json.loads(result.stdout)
    if observation["exit_code"] != expected_exit or observation["response_bytes"] > 4096:
        raise RuntimeError("static command failed or exceeded its output budget")
    if any(observation["observed"].values()):
        raise RuntimeError("static command accessed bound state or performed an external action")
    return observation


def main():
    parser = ArgumentParser()
    parser.add_argument("--entry", type=Path, required=True)
    parser.add_argument("--protected", type=Path, action="append", required=True)
    parser.add_argument("arguments", nargs="+")
    args = parser.parse_args()
    print(json.dumps(trace(args.entry, args.protected, args.arguments), ensure_ascii=True))
    return 0



def check_installations(reader, owner, store):
    """Inspect each actual role from its pinned installed artifact."""
    programs = [
        (reader / "personal.py", "reader", {"lookup", "read", "selected-page", "evidence", "focus", "health", "neighbors", "lookup-timing"}),
        (owner / "personal.py", "reader", {"lookup", "read", "selected-page", "evidence", "health"}),
        (owner / "manage.py", "owner", {"submit", "revise", "edit-prepare", "import-jsonl", "verify-import", "status", "diagnose", "index"}),
        (reader / "feedback.py", "feedback", {"record", "summary"}),
    ]
    observations = []
    static = {"version", "capabilities", "schema"}
    for entry, role, commands in programs:
        release = json.loads((entry.parent / "release.json").read_text(encoding="utf-8"))
        protected = [store, reader / "cards"]
        version = inspect(entry, protected, ["version"])
        view = version["response"]
        assert view["state"] == "ready" and view["role"] == role
        assert view["release"] == release["release"]
        assert view["package_sha256"] == release["application"]["daily.zip"]
        assert view["runtime_access"] == "not_checked"
        capabilities = inspect(entry, protected, ["capabilities"])
        caps = capabilities["response"]
        assert caps["state"] == "capabilities" and caps["role"] == role
        assert caps["profile"] == view["profile"]
        assert set(caps["commands"]) == commands | static
        if "neighbors" in commands:
            assert "agent_knowledge/search/neighbors.py" in release["modules"]
            assert set(view["features"]) == commands
            assert caps["commands"]["neighbors"]["argv"] == ["neighbors", "<ID>", "<REVISION>"]
            assert caps["commands"]["neighbors"]["input"] == {"channel": "none"}
        assert ("neighbors" in caps["schemas"]) == ("neighbors" in commands)
        assert caps["runtime_access"] == "not_checked"
        if role == "reader":
            assert not {"submit", "revise", "verify-import"} & set(caps["schemas"])
        other_role_schema = "verify-import" if role != "owner" else "lookup"
        refusal = inspect(entry, protected, ["schema", other_role_schema], expected_exit=2)
        assert refusal["response"]["state"] == "unsupported_command"
        assert refusal["response"]["next_action"] == "read_capabilities"
        schemas = []
        for name in caps["schemas"]:
            observed = inspect(entry, protected, ["schema", name])
            assert observed["response"]["state"] == "schema"
            assert observed["response"]["name"] == name
            schemas.append(dict(name=name, response_bytes=observed["response_bytes"],
                                observed=observed["observed"]))
        observations.append(dict(role=role, program=entry.name, release=view["release"],
                                 version=version, capabilities=capabilities, schemas=schemas, cross_role_refusal=refusal))
    return observations

if __name__ == "__main__":
    raise SystemExit(main())
