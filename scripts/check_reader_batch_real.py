"""Native reader/owner checks using retained public Issues and original BoolQ rows.

All outputs are new isolated files. Windows access checks use an actual read-only
sharing handle, without changing ACLs, file attributes, data or the application.
"""
from argparse import ArgumentParser
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def read_sharing(path):
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes, close.restype = [wintypes.HANDLE], wintypes.BOOL
    handle = create(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        if not close(handle):
            raise ctypes.WinError(ctypes.get_last_error())


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize
    parser = ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--issues", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timing", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("This check requires Windows and PowerShell 7")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.check_real import PIN, call, digest, save, tree
    from scripts.build_daily import build as build_owner
    from scripts.build_reader import build as build_reader
    from agent_knowledge.storage.safeio import canonical, check_local, new_root

    raw = check_local(args.data).read_bytes()
    assert digest(raw) == PIN
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 3270
    target = check_local(args.output, must_exist=False).resolve()
    assert not target.is_relative_to(ROOT)
    out = new_root(target)
    home = new_root(out / "中文验收")
    store = new_root(home / "data") / "personal-kb"
    call(ROOT / "kb.py", ["--root", str(store), "init", "--project", "public-sources"])
    manifest = {p.relative_to(ROOT / "src").as_posix(): digest(check_local(p).read_bytes())
                for p in (ROOT / "src/agent_knowledge").rglob("*.py")}
    owner_dir, reader_dir = home / "local-owner-v3", home / "local-daily-v4"
    owner_release = build_owner(ROOT / "src", owner_dir, manifest)
    reader_release = build_reader(ROOT / "src", reader_dir, manifest)
    owner, reader = owner_dir / "manage.py", reader_dir / "personal.py"
    sources, records = [], []
    for number in (25, 31, 33):
        source = json.loads(check_local(args.issues / f"issue-{number}.json").read_bytes())
        body = source["body"]
        assert source["issue"]["number"] == number and source["next_offset"] is None
        assert digest(body.encode()) == source["body_sha256"] and "固定" in body
        # Preserve a verbatim 500-character window; choose by byte length only.
        offset = max(range(len(body) - 499), key=lambda n: len(body[n:n + 500].encode()))
        title = body[offset:offset + 500]
        sources.append(dict(issue=number, sha256=source["body_sha256"], title_offset=offset,
                            title_chars=len(title), title_utf8_bytes=len(title.encode())))
        records.append(dict(body=body, meta=dict(title=title, summary=body[:240],
            kind="reference", verification="source_backed", tags=["github"],
            evidence_refs=[dict(id=f"issue-{number}", source_id="github-cxywhite-agent-knowledge-system",
                                summary=source["issue"]["title"])])))
    payload = b"".join(canonical(row) + b"\n" for row in records)
    input_file = home / "公开资料.jsonl"
    with input_file.open("xb") as stream:
        stream.write(payload)
    assert input_file.read_bytes() == payload
    before = tree(store)
    command = ["import-jsonl", "--change-id", "guide"]
    reference = call(owner, command, payload)["result"]

    # Run the exact reviewed documentation block; add only output observation.
    document = (ROOT / "docs/owner-import.md").read_text(encoding="utf-8")
    blocks = re.findall(r"~~~powershell\n(.*?)\n~~~", document, re.S)
    block, = [b for b in blocks if "$start = [Diagnostics.ProcessStartInfo]" in b]
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    script = ("$ErrorActionPreference='Stop'\n$owner=" + quote(owner) + "\n$inputFile=" +
              quote(input_file) + "\n" + block + "\n$preview | ConvertTo-Json -Depth 40 -Compress\n")
    ps = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                        capture_output=True, cwd=home, timeout=60)
    with (out / "powershell-observation.txt").open("xb") as stream:
        stream.write(ps.stdout + ps.stderr)
    assert ps.returncode == 0, ps.stderr[:200]
    json_line, = [line for line in ps.stdout.decode("utf-8-sig").splitlines() if line.startswith('{"ok":')]
    observed = json.loads(json_line)["result"]
    assert observed["count"] == 3 and observed["request_digest"] == reference["request_digest"]
    assert tree(store) == before
    receipt = call(owner, [*command, "--reviewed", reference["request_digest"], "--apply"], payload)["result"]
    save(out / "import-receipt.json", receipt)
    before = tree(store)
    # New invalid copy only; the original JSONL and its bytes remain intact.
    malformed = canonical(records[0]) + b"\n" + canonical(records[1])[:-1] + b"\n"
    bad_file = home / "格式不完整的副本.jsonl"
    with bad_file.open("xb") as stream:
        stream.write(malformed)
    refused = call(owner, ["import-jsonl", "--change-id", "invalid-copy"], bad_file.read_bytes(), (2,))
    assert refused["error"] == "invalid_json" and refused["detail"] == "line 2"
    assert tree(store) == before and input_file.read_bytes() == payload

    query = canonical(dict(q="固定"))  # A verbatim phrase present in all three originals.
    response = call(reader, data=query)
    identities = {(row["id"], row["revision"]) for row in receipt["entries"]}
    assert response["state"] == "review" and len(canonical(response)) + 1 <= 4096
    assert {(row["id"], row["revision"]) for row in response["matches"]} == identities
    assert any(row.get("title_truncated") for row in response["matches"])
    page_calls = 0
    for original, ref in zip(records, receipt["entries"]):
        stored = call(ROOT / "kb.py", ["--root", str(store), "read", ref["id"],
                                      "--revision", ref["revision"]])["result"]["entries"][0]
        assert stored["meta"]["title"] == original["meta"]["title"]
        view = call(reader, ["read", ref["id"], ref["revision"]], accepted=(0, 2))
        if view["state"] == "budget_blocked":
            assert view["mode"] == "selected-page"
            offset, pieces = 0, []
            while offset is not None:
                piece = call(reader, ["selected-page", ref["id"], ref["revision"], str(offset)])
                assert piece["offset"] == offset and piece["id"] == ref["id"]
                pieces.append(piece["body"])
                offset = piece["next_offset"]
                page_calls += 1
            assert "".join(pieces) == original["body"]
        else:
            assert view["state"] == "review" and view["body"] == original["body"]
    assert tree(store) == before

    # A native Windows sharing restriction denies writable handles, not reads.
    real_row = rows[0]
    attempted = canonical(dict(change_id="readonly-refusal", candidate_revision="1",
        body=real_row["passage"], meta=dict(title=real_row["question"], summary=real_row["passage"][:240])))
    with read_sharing(store / "writer.lock"):
        committed = call(owner, ["status", "submit", "guide", "1"])["result"]
        missing = call(owner, ["status", "submit", "readonly-refusal", "1"])["result"]
        assert committed["entries"] == receipt["entries"] and missing["state"] == "not_acknowledged"
        assert call(reader, data=query)["state"] == "review"
        for argv, data in ((["index"], b""), (["submit"], attempted)):
            denial = call(owner, argv, data, (2,))
            assert denial["error"] in ("lock_access_denied", "lock_unavailable")
    assert tree(store) == before
    timing_results = []
    if args.timing:
        caps = call(reader, ["capabilities"])
        assert "lookup-timing" in caps["commands"]
        assert call(reader, ["schema", "lookup-timing"])["state"] == "schema"
        for repetition in range(6):
            pair = {}
            for label, argv in (("normal", []), ("diagnostic", ["lookup-timing"])):
                start = time.perf_counter_ns()
                value = call(reader, argv, query)
                pair[label + "_end_to_end_ns"] = time.perf_counter_ns() - start
                pair[label] = value
            normal = dict(pair.pop("normal"))
            normal.pop("release", None); normal.pop("trial_id", None)
            measured = pair["diagnostic"]
            assert measured["lookup_state"] == normal["state"] == "review"
            assert measured["normal_result_sha256"] == digest(canonical(normal) + b"\n")
            assert sum(measured["stages"].values()) == measured["measured_total"]
            assert measured["launcher_included"] and all(v >= 0 for v in measured["stages"].values())
            assert {"lock_acquire", "snapshot_validation", "index_read", "ranking"} <= measured["stages"].keys()
            assert "固定" not in json.dumps(measured, ensure_ascii=False) and len(canonical(measured)) + 1 <= 4096
            timing_results.append(pair)
        import msvcrt
        with (store / "writer.lock").open("r+b") as stream:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                child = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-B", str(reader), "lookup-timing"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                child.stdin.write(query); child.stdin.close()
                time.sleep(1)
            finally:
                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        waited = json.loads(child.stdout.read())
        errors = child.stderr.read()
        assert child.wait(timeout=30) == 0, errors[:200]
        assert waited["stages"]["lock_acquire"] > 300_000_000
        assert waited["normal_result_sha256"] == timing_results[0]["diagnostic"]["normal_result_sha256"]
        save(out / "contended-timing.json", waited)
        failed = call(reader, ["lookup-timing"], b'{"q":', (2,))
        assert failed["lookup_state"] == "invalid_query"
        save(out / "invalid-query-timing.json", failed)
        assert tree(store) == before
    report = dict(state="passed", source_sha256=PIN, source_issues=sources, modules=manifest,
        owner=owner_release, reader=reader_release, powershell_binary_preview=True,
        malformed_line=2, unicode_path=True, candidate_identities=3, original_titles_retained=True,
        body_page_calls=page_calls, native_read_sharing_status=True, refused_writes=["index", "submit"],
        store_unchanged_in_read_phases=True, timing=timing_results,
        scope="native installed entries on isolated real sources; no production access or ACL changes",
        not_tested=["permission_revocation", "identity_drift", "remote_services", "pure_500_Han_titles"])
    save(out / "acceptance.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in ("modules", "owner", "reader", "timing", "source_issues")}))


if __name__ == "__main__":
    main()
