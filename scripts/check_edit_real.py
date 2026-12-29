"""Exercise owner edits through native entry points on isolated original BoolQ data."""
from argparse import ArgumentParser
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use isolated, non-optimized Python with bytecode disabled")
    parser = ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.build_daily import build
    from scripts.check_real import PIN, call, digest, save, tree
    from agent_knowledge.storage.safeio import canonical, check_local, new_root

    raw = check_local(args.data).read_bytes()
    assert digest(raw) == PIN
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 3270
    eligible = [r for r in rows if len(r["passage"]) <= 5000 and len(r["question"]) <= 240
                and r["question"].isprintable()]
    source = max(eligible, key=lambda r: len(r["passage"].encode()))
    companion, later = [r for r in eligible if r["idx"] != source["idx"]][:2]
    out = check_local(args.output, must_exist=False).resolve()
    if out.is_relative_to(ROOT):
        raise SystemExit("Use a fresh output outside the repository")
    out = new_root(out)
    store = new_root(out / "data") / "personal-kb"
    cli = ROOT / "kb.py"
    call(cli, ["--root", str(store), "init", "--project", "boolq"])
    manifest = {p.relative_to(ROOT / "src").as_posix(): digest(check_local(p).read_bytes())
                for p in (ROOT / "src/agent_knowledge").rglob("*.py")}
    package = out / "local-owner-v3"
    release = build(ROOT / "src", package, manifest)
    owner, reader = package / "manage.py", package / "personal.py"

    def invoke(command, value=None, accepted=(0,)):
        return call(owner, command, b"" if value is None else canonical(value), accepted)

    def import_row(row, change, *, excerpt=False, related=()):
        body = row["passage"][:240] if excerpt else row["passage"]
        record = dict(body=body, meta=dict(title=row["question"], summary=body[:160],
            kind="reference", verification="source_backed", tags=["boolq"],
            question_aliases=[row["question"]], related_ids=list(related),
            preconditions=[dict(field="source_sha256", op="eq", value=PIN)],
            evidence_refs=[dict(id=f"row-{row['idx']}", source_id="superglue-boolq-validation",
                                summary=body, agent_visible=True)]))
        payload = canonical(record) + b"\n"
        command = ["import-jsonl", "--change-id", change]
        preview = call(owner, command, payload)["result"]
        return call(owner, [*command, "--reviewed", preview["request_digest"], "--apply"], payload)["result"]["entries"][0]

    related = import_row(companion, "boolq-edit-companion")
    original_ref = import_row(source, "boolq-edit-excerpt", excerpt=True, related=[related["id"]])
    before = tree(store)
    raw_record = call(cli, ["--root", str(store), "read", original_ref["id"],
                           "--revision", original_ref["revision"]])["result"]["entries"][0]
    assert tree(store) == before
    page_counts = []

    def prepare(ref):
        request = dict(id=ref["id"], base_revision=ref["revision"], offset=0)
        pieces, pin, generation, pages = [], None, None, []
        while True:
            page = invoke(["edit-prepare"], request)["result"]
            assert len(canonical(dict(ok=True, result=page))) + 1 <= 4096
            assert page["id"] == ref["id"] and page["base_revision"] == ref["revision"]
            pin, generation = pin or page["document_sha256"], generation or page["generation"]
            assert page["document_sha256"] == pin and page["generation"] == generation
            assert page["offset"] == request["offset"]
            pieces.append(page["text"])
            pages.append(page)
            if page["next_offset"] is None:
                break
            request.update(offset=page["next_offset"], generation=generation)
        text = "".join(pieces)
        assert digest(text.encode()) == pin and len(text) == page["total_chars"]
        page_counts.append(len(pages))
        return json.loads(text), pages

    document, pages = prepare(original_ref)
    save(out / "original-edit-pages.json", pages)
    assert document["body"] == raw_record["body"] and document["meta"] == raw_record["meta"]
    assert document["project"] == raw_record["scope"]["project"] and document["space"] == raw_record["scope"]["space"]
    assert tree(store) == before
    refused = call(reader, ["edit-prepare"], canonical(dict(id=original_ref["id"],
                   base_revision=original_ref["revision"])), accepted=(2,))
    assert refused["state"] == "unsupported_command"
    request = copy.deepcopy(document)
    request.update(change_id="boolq-edit-full-source", candidate_revision="1", body=source["passage"])
    request["meta"]["summary"] = source["passage"][:2000]
    request["meta"]["preconditions"].append(dict(field="source_row", op="eq", value=source["idx"]))
    request["meta"]["evidence_refs"].append(dict(id=f"row-{source['idx']}-full",
        source_id="superglue-boolq-validation", summary=source["passage"], agent_visible=True))
    preview = invoke(["revise", "--edit"], request)["result"]
    assert preview["state"] == "preview" and preview["body_changed"] and preview["scope_preserved"]
    assert preview["changed_metadata_fields"] == ["evidence_refs", "preconditions", "summary"]
    generic = call(cli, ["--root", str(store), "revise", "--edit"], canonical(request))["result"]
    assert generic["request_digest"] == preview["request_digest"]
    apply = ["revise", "--edit", "--reviewed", preview["request_digest"], "--apply"]
    changed = copy.deepcopy(request)
    changed["meta"]["summary"] = source["passage"][:160]
    assert invoke(apply, changed, (2,))["error"] == "review_digest_mismatch"
    assert call(cli, ["--root", str(store), "revise", "--edit", "--apply"],
                canonical(request), accepted=(2,))["error"] == "review_digest_required"
    assert tree(store) == before
    receipt = invoke(apply, request)["result"]
    current = receipt["entries"][0]
    assert current["state"] == "saved" and receipt["searchable_generation"]
    after = tree(store)
    assert all(after.get(name) == pin for name, pin in before.items())
    assert invoke(apply, request)["result"]["entries"] == receipt["entries"]
    status = invoke(["status", "revise", request["change_id"], "1"])["result"]
    assert status["entries"] == receipt["entries"]
    revised, current_pages = prepare(current)
    assert revised["meta"] == request["meta"] and revised["body"] == request["body"]
    assert (revised["space"], revised["project"]) == (document["space"], document["project"])
    old = call(cli, ["--root", str(store), "read", original_ref["id"],
                    "--revision", original_ref["revision"]])["result"]["entries"][0]
    assert old["body"] == document["body"] and old["meta"] == document["meta"]
    assert invoke(["edit-prepare"], dict(id=original_ref["id"], base_revision=original_ref["revision"]),
                  (2,))["error"] == "stale_base_revision"
    stale = dict(request, change_id="boolq-edit-stale-review")
    assert invoke(["revise", "--edit"], stale, (2,))["error"] == "stale_base_revision"
    view = call(reader, ["read", current["id"], current["revision"]], accepted=(2,))
    assert view["state"] == "budget_blocked" and view["summary"] == request["meta"]["summary"][:300]
    offset, chunks = 0, []
    while offset is not None:
        page = call(reader, ["selected-page", current["id"], current["revision"], str(offset)])
        assert page["conditions"]["preconditions"] == request["meta"]["preconditions"]
        chunks.append(page["body"])
        offset = page["next_offset"]
    assert "".join(chunks) == source["passage"] and tree(store) == after

    pending = dict(revised, change_id="boolq-edit-followup", candidate_revision="1")
    pending_preview = invoke(["revise", "--edit"], pending)["result"]
    import_row(later, "boolq-edit-later-import")
    changed_generation = tree(store)
    failure = invoke(["revise", "--edit", "--reviewed", pending_preview["request_digest"], "--apply"],
                     pending, (2,))
    assert failure["error"] == "generation_changed"
    continuation = dict(id=current["id"], base_revision=current["revision"],
                        offset=current_pages[0]["next_offset"], generation=revised["edit_generation"])
    assert invoke(["edit-prepare"], continuation, (2,))["error"] == "generation_changed"
    assert tree(store) == changed_generation
    save(out / "edit-receipt.json", receipt)
    summary = dict(state="passed", source_sha256=PIN,
        source_rows=[companion["idx"], source["idx"], later["idx"]], release=release["release"],
        full_metadata_roundtrip=True, changed_metadata_fields=preview["changed_metadata_fields"],
        unmodified_fields_preserved=True, old_revision_preserved=True, old_files_preserved=True,
        exact_replay=True, read_only_reader_refused=True, wrong_digest_refused=True,
        missing_digest_refused=True, stale_revision_refused=True, generation_change_refused=True,
        preview_and_read_writes=0, edit_page_counts=page_counts, body_pages=len(chunks),
        not_exercised=["scope_revocation", "disputed_record", "hidden_dependency", "acl_denial", "process_interruption"])
    save(out / "acceptance.json", summary)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
