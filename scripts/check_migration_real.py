"""Observe native migration with retained public schema-2 inputs; never alter sources."""
from argparse import ArgumentParser
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def save(path, value):
    raw = encoded(value) + b"\n"
    with path.open("xb") as f:
        f.write(raw)
    assert path.read_bytes() == raw


def tree(folder):
    return {p.relative_to(folder).as_posix(): sha(p.read_bytes())
            for p in folder.rglob("*") if p.is_file()}


@contextmanager
def read_sharing(path):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    handle = create(str(path), 0x80000000, 1, None, 3, 0x80, None)
    assert handle != ctypes.c_void_p(-1).value
    try:
        yield
    finally:
        assert close(handle)


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
    ap = ArgumentParser()
    ap.add_argument("--checkout", required=True, type=Path)
    ap.add_argument("--sources", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--historical", action="store_true")
    args = ap.parse_args()
    checkout, sources, out = (p.resolve() for p in (args.checkout, args.sources, args.output))
    assert (checkout / "kb.py").is_file() and not out.exists()
    assert not out.is_relative_to(checkout) and not out.is_relative_to(sources)
    provenance = json.loads((sources / "provenance.json").read_text(encoding="utf-8"))
    assert provenance["boolq_sha256"] == "0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9"
    for folder, pins in provenance["files"].items():
        assert tree(sources / folder) == pins
    frozen = tree(sources)
    modules = tree(checkout / "src")
    out.mkdir()
    calls = []

    def call(label, argv, payload=None, accepted=(0,)):
        start = time.perf_counter_ns()
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", str(checkout / "kb.py"), *argv],
                           input=b"" if payload is None else encoded(payload), capture_output=True, cwd=checkout)
        elapsed = time.perf_counter_ns() - start
        result = dict(argv=argv, stdin=payload, exit_code=p.returncode, stdout=p.stdout.decode("utf-8"),
                      stderr=p.stderr.decode("utf-8"), elapsed_ns=elapsed)
        save(out / (label + ".json"), result)
        calls.append(dict(label=label, exit_code=p.returncode, elapsed_ns=elapsed))
        assert p.returncode in accepted, (label, result)
        value = json.loads(p.stdout)
        print(json.dumps(dict(call=label, exit_code=p.returncode, state=value.get("error", value.get("result", {}).get("state", "returned")))), flush=True)
        return value

    caps = call("capabilities", ["capabilities"])["result"]
    preview_supported = caps.get("migration", {}).get("preview") == "read-only"
    count_results, relation_results = [], []
    namespace = provenance["namespace"]

    def init(name):
        folder = out / name
        call(name + "-init", ["--root", str(folder), "init", "--project", "public-sources"])
        return folder

    def migrate_args(store, source, operation):
        return ["--root", str(store), "migrate-v2", str(sources / source), "--namespace", namespace,
                "--project", "public-sources", "--change-id", operation]

    def native_export(label, store, expected, receipt):
        # Export is a native product output, not a reconstruction of store internals.
        target = out / (label + "-export")
        before = tree(store)
        exported = call(label + "-export-call", ["--root", str(store), "export-tree", str(target)])["result"]
        assert tree(store) == before
        manifest = json.loads((target / "manifest.json").read_bytes())
        assert exported["manifest"] == manifest
        actual = {}
        for row in manifest["files"]:
            p = target / row["path"]
            raw = p.read_bytes()
            assert len(raw) == row["size"] and sha(raw) == row["sha256"]
            if p.name == "meta.json":
                item = json.loads(raw)
                body = (p.parent / "content.md").read_bytes()
                assert sha(body) == item["content_digest"]
                legacy = item["meta"]["legacy"]
                old = legacy["id"]
                if old in expected:
                    source, index_row = expected[old]
                    original_body = (sources / source / index_row["path"]).read_bytes()
                    original_meta = json.loads((sources / source / (index_row["path"][:-3] + ".json")).read_bytes())
                    assert body == original_body and legacy["metadata"] == original_meta
                    assert item["meta"]["title"] == original_meta["title"]
                    assert item["id"] == receipt["mapping"][old]
                    for field in ("related_ids", "replacement_ids"):
                        refs = original_meta.get(field, [])
                        assert item["meta"][field] == [receipt["mapping"].get(x, x) for x in refs]
                    actual[old] = dict(id=item["id"], revision=item["revision"], body_sha256=sha(body))
        assert set(actual) == set(expected)
        return actual

    def expected_rows(source):
        index = json.loads((sources / source / "INDEX.json").read_bytes())
        return {r["id"]: (source, r) for r in index["entries"]}

    for count in (1000, 1001, 2000, 2001):
        name = f"count-{count}"
        store = init(name)
        before = tree(store)
        argv = migrate_args(store, name, name)
        if count > 1000:
            if preview_supported:
                rejected = call(name + "-preview", [*argv, "--preview"], accepted=(2,))
                assert rejected["error"] == "batch_limit" and tree(store) == before
            rejected = call(name + "-commit", argv, accepted=(2,))
            if not args.historical:
                assert rejected["error"] == "batch_limit"
            assert tree(store) == before
            count_results.append(dict(count=count, state="rejected_before_write", error=rejected["error"]))
            continue
        reviewed = []
        if preview_supported:
            preview = call(name + "-preview", [*argv, "--preview"])["result"]
            assert preview["state"] == "preview" and preview["count"] == count and tree(store) == before
            wrong = call(name + "-wrong-digest", [*argv, "--reviewed", "0" * 64], accepted=(2,))
            assert wrong["error"] == "review_digest_mismatch" and tree(store) == before
            reviewed = ["--reviewed", preview["request_digest"]]
        receipt = call(name + "-commit", [*argv, *reviewed])["result"]
        assert len(receipt["entries"]) == len(receipt["mapping"]) == count
        assert all(r["state"] == "saved" for r in receipt["entries"]) and receipt["searchable_generation"]
        after = tree(store)
        status = call(name + "-status", ["--root", str(store), "status", "--operation", "migrate", "--change-id", name])["result"]
        assert status["entries"] == receipt["entries"] and tree(store) == after
        replay = call(name + "-known-success-replay", [*argv, *reviewed])["result"]
        assert replay == receipt and tree(store) == after
        actual = native_export(name, store, expected_rows(name), receipt)
        save(out / (name + "-bodies.json"), actual)
        count_results.append(dict(count=count, state="committed_and_read_back", bodies=len(actual), idempotent=True))

    for name in ("one-way", "bidirectional", "replacement", "external", "missing-external", "self-reference"):
        store = init(name)
        if name == "external":
            seed = call(name + "-seed", migrate_args(store, "external-seed", "external-seed"))["result"]
            assert seed["mapping"]["issue-9"] == provenance["external_target"]
        source = "external" if name == "missing-external" else name
        argv = migrate_args(store, source, name)
        before = tree(store)
        reject = name in ("missing-external", "self-reference") or (args.historical and name in ("one-way", "bidirectional", "replacement"))
        reviewed = []
        if preview_supported:
            result = call(name + "-preview", [*argv, "--preview"], accepted=(2,) if reject else (0,))
            assert tree(store) == before
            if not reject:
                preview = result["result"]
                assert preview["state"] == "preview" and preview["count"] == len(expected_rows(source))
                reviewed = ["--reviewed", preview["request_digest"]]
        result = call(name + "-commit", [*argv, *reviewed], accepted=(2,) if reject else (0,))
        if reject:
            assert result["error"] in ("invalid_relation", "invalid_id") and tree(store) == before
            relation_results.append(dict(case=name, state="rejected_before_write", error=result["error"]))
        else:
            receipt = result["result"]
            after = tree(store)
            replay = call(name + "-known-success-replay", [*argv, *reviewed])["result"]
            assert replay == receipt and tree(store) == after
            actual = native_export(name, store, expected_rows(source), receipt)
            relation_results.append(dict(case=name, state="preserved", records=len(actual)))
    if preview_supported:
        store = init("review-binding")
        argv = migrate_args(store, "one-way", "review-binding")
        before = tree(store)
        if os.name == "nt":
            with read_sharing(store / "writer.lock"):
                preview = call("read-sharing-preview", [*argv, "--preview"])["result"]
                denied = call("read-sharing-commit", [*argv, "--reviewed", preview["request_digest"]], accepted=(2,))
                assert denied["error"] == "lock_access_denied" and tree(store) == before
        else:
            preview = call("review-binding-preview", [*argv, "--preview"])["result"]
        changed = migrate_args(store, "bidirectional", "review-binding")
        mismatch = call("changed-relationship-review", [*changed, "--reviewed", preview["request_digest"]], accepted=(2,))
        assert mismatch["error"] == "review_digest_mismatch" and tree(store) == before
        denied = call("mixed-preview-commit-options", [*argv, "--preview", "--reviewed", preview["request_digest"]], accepted=(2,))
        assert denied["error"] == "invalid_arguments" and tree(store) == before
        receipt = call("review-binding-commit", [*argv, "--reviewed", preview["request_digest"]])["result"]
        assert len(receipt["entries"]) == 2
    assert tree(sources) == frozen and tree(checkout / "src") == modules
    report = dict(state="passed", historical=args.historical, preview_supported=preview_supported,
        source_sha256=provenance["boolq_sha256"], source_files_unchanged=True, modules=modules,
        counts=count_results, relations=relation_results, calls=calls,
        preview_and_rejection_writes=0, not_exercised=["process interruption", "revoked identity", "all ACL combinations", "default recovery capacity"])
    save(out / "acceptance.json", report)
    print(json.dumps({k:v for k,v in report.items() if k not in ("modules", "calls")}), flush=True)


if __name__ == "__main__":
    main()
