"""Real-source regression on a fresh isolated store; all artifacts are retained.

Input is the pinned SuperGLUE BoolQ validation split. Questions and passages
are used verbatim; metadata only records their source and current import.
No synthetic questions, fault injection, personal database or model calls.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib
import json
from pathlib import Path
import pkgutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PIN = "0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, data):
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)


def tree(folder):
    return {p.relative_to(folder).as_posix(): digest(p.read_bytes())
            for p in folder.rglob("*") if p.is_file()}


def call(script, args=(), data=b"", accepted=(0,)):
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", str(script), *args],
                            input=data, capture_output=True, timeout=60, cwd=script.parent.parent)
    assert result.returncode in accepted, (script.name, result.returncode, result.stdout[:200])
    return json.loads(result.stdout)


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use isolated, non-optimized Python with bytecode writes disabled")
    parser = ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from agent_knowledge.storage.safeio import canonical, check_local, new_root
    from agent_knowledge.storage.store import Store
    from agent_knowledge.records.batch import parse_lines
    from agent_knowledge.records.service import Service
    from agent_knowledge.records.receipt_verify import verify_import
    from agent_knowledge.search.agent import selected
    from agent_knowledge.search.health import reader_health
    from scripts.build_daily import build as build_owner
    from scripts.build_reader import build as build_reader
    from io import BytesIO
    import agent_knowledge

    modules = 0
    for info in pkgutil.walk_packages(agent_knowledge.__path__, agent_knowledge.__name__ + "."):
        module = importlib.import_module(info.name)
        assert Path(module.__file__).resolve().is_relative_to(ROOT / "src")
        modules += 1
    data = check_local(args.data).read_bytes()
    assert digest(data) == PIN
    source = [json.loads(line) for line in data.splitlines()]
    assert len(source) == 3270
    # First 59 eligible originals plus the longest eligible passage for pagination.
    # Selection uses no labels and never rewrites a question or passage.
    eligible = [row for row in source if len(row["passage"]) <= 5000 and
                len(row["question"]) <= 240 and row["question"].isprintable()]
    longest = max(eligible, key=lambda row: len(row["passage"].encode()))
    rows = [row for row in eligible if row["idx"] != longest["idx"]][:59] + [longest]
    assert len(rows) == 60
    target = check_local(args.output.absolute(), must_exist=False)
    # Keep parent traversals out of immutable launcher path bindings.
    target = check_local(target.resolve(), must_exist=False)
    if target.resolve().is_relative_to(ROOT):
        raise SystemExit("Validation output must be outside the source repository")
    out = new_root(target)
    (out / "data").mkdir()
    store = Store.create(out / "data" / "personal-kb", project="boolq")
    service = Service(store)
    records = []
    for row in rows:
        body = row["passage"]
        records.append(dict(body=body, meta=dict(title=row["question"],
            summary=body[:2000], kind="reference", verification="source_backed",
            project_ids=["boolq"], evidence_refs=[dict(id="row-" + str(row["idx"]),
                source_id="superglue-boolq-validation", summary=body, agent_visible=True)])))
    payload = b"".join(canonical(row) + b"\n" for row in records)
    requests = parse_lines(BytesIO(payload), "boolq-real-import", "1")
    before = tree(store.root)
    preview = service.submit_batch(requests, owner_import=True, preview=True, with_budget=True)
    assert tree(store.root) == before
    assert len(preview["reading"]) == len(records)
    for row, reading in zip(rows, preview["reading"]):
        if "/" in row["passage"]:
            assert reading["evidence_pageable"] == 0 and reading["evidence_filtered"] == 1
            assert reading["warnings"] == ["agent_visible_evidence_filtered"]
        assert "summary" not in reading and "body" not in reading
    assert any(r["evidence_filtered"] for r in preview["reading"])
    assert any(r["evidence_pageable"] for r in preview["reading"])
    manifest = {p.relative_to(ROOT / "src").as_posix(): digest(check_local(p).read_bytes())
                for p in (ROOT / "src" / "agent_knowledge").rglob("*.py")}
    owner = out / "local-owner-v3"
    reader = out / "local-daily-v4"
    owner_release = build_owner(ROOT / "src", owner, manifest)
    reader_release = build_reader(ROOT / "src", reader, manifest)
    manage, personal = owner / "manage.py", reader / "personal.py"
    from scripts.check_catalog import check_installations
    unchanged = tree(store.root)
    catalog_checks = check_installations(reader, owner, store.root)
    assert tree(store.root) == unchanged
    save(out / "catalog-observations.json", catalog_checks)
    receipt = call(manage, ["import-jsonl", "--change-id", "boolq-real-import", "--apply"], payload)["result"]
    assert receipt["reading"] == preview["reading"]
    save(out / "import-receipt.json", receipt)
    assert call(personal, ["version"])["release"] == reader_release["release"]
    health = call(personal, ["health"])
    assert health["state"] == "ready" and health["read_only_filesystem_supported"] is True
    before = tree(store.root)
    # Verify actual bytes against their original public source, over real CLI pages.
    start = time.perf_counter()
    pages = []
    cursor, generation = 0, None
    while cursor is not None:
        req = dict(change_id="boolq-real-import", offset=cursor, generation=generation,
                   expected_bodies=[dict(line=i + 1, sha256=digest(rows[i]["passage"].encode()))
                                    for i in range(cursor, min(cursor + 20, len(rows)))])
        result = call(manage, ["verify-import"], canonical(req))["result"]
        assert result["committed"] and result["index_current"] and not result["incomplete_artifacts"]
        assert result["counts"]["checked"] == result["counts"]["expected_matched"]
        assert result["counts"]["body_integrity"] == result["counts"]["checked"]
        assert result["counts"]["current_revision"] == result["counts"]["checked"]
        assert all(a["reasons"] == ["visible_evidence_filtered"] for a in result["anomalies"])
        pages.append(result)
        cursor, generation = result["next_offset"], result["generation"]
    batch_seconds = time.perf_counter() - start
    assert sum(p["counts"]["checked"] for p in pages) == len(rows)
    save(out / "verification-pages.json", pages)
    assert tree(store.root) == before
    # Every source is read through the actual packaged reader and its paging API.
    start = time.perf_counter()
    page_calls = 0
    for row, ref, reading in zip(rows, receipt["entries"], preview["reading"]):
        view = call(personal, ["read", ref["id"], ref["revision"]], accepted=(0, 2))
        if view["state"] == "budget_blocked":
            assert view["mode"] == "selected-page"
            offset, chunks = 0, []
            while offset is not None:
                piece = call(personal, ["selected-page", ref["id"], ref["revision"], str(offset)])
                assert piece["offset"] == offset and piece["state"] == "review"
                chunks.append(piece["body"])
                offset = piece["next_offset"]
                page_calls += 1
            assert "".join(chunks) == row["passage"]
        else:
            assert view["state"] == "review" and view["body"] == row["passage"]
        assert view["evidence_pageable"] == reading["evidence_pageable"]
        summaries, number = [], 1
        while reading["evidence_pageable"] and number is not None:
            evidence = call(personal, ["evidence", ref["id"], ref["revision"], str(number)])
            summaries.extend(item["summary"] for item in evidence["evidence"])
            number = evidence["next_page"]
        if reading["evidence_pageable"]:
            assert "".join(summaries) == row["passage"]
    read_seconds = time.perf_counter() - start
    assert page_calls > 0, "long original passage must exercise body pagination"
    # Concurrent requests use the unchanged original questions, without timing injection.
    def query(row):
        response = call(personal, data=canonical({"q": row["question"]}))
        assert response["state"] in ("review", "no_candidate")
        return response["state"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        states = list(pool.map(query, rows))
    assert tree(store.root) == before
    # A real second archival batch makes a previously returned cursor stale.
    additional = next(row for row in source if row not in rows and len(row["passage"]) <= 5000)
    body = additional["passage"]
    actual_request = dict(change_id="boolq-next-import", candidate_revision="1", body=body,
                          meta=dict(title=additional["question"], summary=body[:2000],
                                    project_ids=["boolq"]))
    def mixed_query(row):
        response = call(personal, data=canonical({"q": row["question"]}), accepted=(0, 2))
        assert response["state"] in ("review", "no_candidate", "incomplete")
        return response["state"]
    with ThreadPoolExecutor(max_workers=5) as pool:
        writer = pool.submit(service.submit, actual_request)
        pending = [pool.submit(mixed_query, row) for row in rows[:12]]
        concurrent_states = [future.result() for future in pending]
        assert writer.result()["local_ack"]
    # A separate real record is presented to the read-only service once.
    refused_source = next(row for row in source if row not in rows and row != additional
                          and len(row["passage"]) <= 5000)
    before_refusal = tree(store.root)
    from agent_knowledge.storage.safeio import KBError
    try:
        Service(Store(store.root, read_only=True)).submit(dict(
            change_id="boolq-read-only-attempt", candidate_revision="1",
            body=refused_source["passage"], meta=dict(title=refused_source["question"],
                summary=refused_source["passage"][:2000], project_ids=["boolq"])))
    except KBError as error:
        assert error.code == "read_only_storage"
    else:
        raise AssertionError("read-only store accepted a write")
    assert tree(store.root) == before_refusal
    changed = verify_import(service, dict(change_id="boolq-real-import", offset=20, generation=generation))
    assert changed["state"] == "generation_changed"
    assert reader_health(store.root)["state"] == "ready"
    generic = call(ROOT / "kb.py", ["--root", str(store.root), "verify-import"],
                   canonical(dict(change_id="boolq-real-import")))["result"]
    assert generic["counts"]["checked"] == 20 and generic["committed"]
    assert call(ROOT / "kb.py", ["--root", str(store.root), "reader-health"])["result"]["state"] == "ready"
    from scripts.check_issue_real import exercise as exercise_issue
    issue_records = [dict(title=row["question"], body=row["passage"]) for row in rows if len(row["question"]) <= 160][:3]
    issue_report = exercise_issue(issue_records, out / "issue-feedback")
    summary = dict(schema="real-source-acceptance/1", source_sha256=PIN,
        offline_issue_records=issue_report["records"],
        source_rows=[r["idx"] for r in rows], imported=len(rows),
        modules_imported=modules, preview_writes=0, verification_writes=0,
        verified=sum(p["counts"]["checked"] for p in pages),
        evidence_filtered=sum(r["evidence_filtered"] for r in preview["reading"]),
        evidence_pageable=sum(r["evidence_pageable"] for r in preview["reading"]),
        verification_pages=len(pages), verification_seconds=batch_seconds,
        reader_seconds=read_seconds, reader_body_pages=page_calls,
        query_review=states.count("review"), query_no_candidate=states.count("no_candidate"),
        real_followup_detected=changed["state"], concurrent_read_write=concurrent_states,
        read_only_write_refused=True, reader=reader_release,
        owner=owner_release, health=health,
        not_exercised=["acl_denial", "lock_timeout", "scope_revocation", "identity_drift",
                       "concurrent_multiple_writers", "private_or_unavailable_evidence"])
    save(out / "acceptance.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("reader", "owner", "source_rows")},
                     ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
