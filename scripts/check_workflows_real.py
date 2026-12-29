"""Exercise the installed owner, reader and portability CLI on isolated BoolQ copies."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or not sys.flags.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use isolated, non-optimized Python with bytecode disabled")
    parser = ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.build_daily import build
    from scripts.check_real import PIN, call, digest, save, tree
    from agent_knowledge.storage.safeio import canonical, check_local, new_root, write_new

    raw = check_local(args.data).read_bytes()
    assert digest(raw) == PIN
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 3270
    path = check_local(args.output, must_exist=False).resolve()
    if path.is_relative_to(ROOT):
        raise SystemExit("Use a fresh directory outside the source repository")
    out = new_root(path)
    store = new_root(out / "data") / "personal-kb"
    cli = ROOT / "kb.py"

    def kb(*args, accepted=(0,)):
        return call(cli, ["--root", str(store), *args], accepted=accepted)

    kb("init", "--project", "boolq")
    manifest = {p.relative_to(ROOT / "src").as_posix(): digest(check_local(p).read_bytes())
                for p in (ROOT / "src" / "agent_knowledge").rglob("*.py")}
    package = out / "local-owner-v3"
    release = build(ROOT / "src", package, manifest)
    owner, reader = package / "manage.py", package / "personal.py"
    # Expand a verbatim excerpt to the complete original passage in a later revision.
    batch = []
    for i, row in enumerate(rows[:3]):
        body = row["passage"]
        title = body.split(" -- ", 1)[0]
        meta = dict(title=title, summary=title, kind="reference", verification="source_backed",
                    question_aliases=[row["question"]] if i == 0 else [],
                    evidence_refs=[dict(id=f"row-{row['idx']}", source_id="superglue-boolq-validation",
                                        summary=title, agent_visible=True)])
        batch.append(canonical(dict(body=body[:240] if i == 0 else body, meta=meta)) + b"\n")
    payload = b"".join(batch)
    before = tree(store)
    command = ["import-jsonl", "--change-id", "boolq-workflow"]
    preview = call(owner, command, payload)["result"]
    assert preview["distinct_pageable_sources_in_batch"] == 1
    assert preview["near_duplicate_check"] == "not_performed"
    apply = [*command, "--reviewed", preview["request_digest"], "--apply"]
    assert call(owner, apply, b"".join(reversed(batch)), (2,))["error"] == "review_digest_mismatch"
    status = ["status", "submit", "boolq-workflow", "1"]
    assert call(owner, status)["result"]["state"] == "not_acknowledged"
    assert tree(store) == before
    receipt = call(owner, apply, payload)["result"]
    refs = receipt["entries"]
    before = tree(store)
    assert call(owner, status)["result"]["entries"] == refs
    assert call(owner, apply, payload)["result"]["entries"] == refs
    check = call(owner, ["verify-import"], canonical(dict(change_id="boolq-workflow")))["result"]
    assert check["counts"]["evidence_pageable"] == 3
    assert check["counts"]["distinct_pageable_sources_on_page"] == 1
    query = dict(change_id="boolq-workflow", generation=check["generation"],
                 queries=[dict(line=i+1, kind="natural" if i else "alias", q=row["question"])
                          for i, row in enumerate(rows[:3])])
    probe = call(owner, ["verify-import", "--probe"], canonical(query))["result"]
    assert probe["state"] == "probed" and len(probe["results"]) == 3
    for i, (ref, result) in enumerate(zip(refs, probe["results"])):
        hits = call(reader, data=canonical(dict(q=rows[i]["question"])))["matches"]
        expected = next((n for n, hit in enumerate(hits, 1)
                         if (hit["id"], hit["revision"]) == (ref["id"], ref["revision"])), None)
        assert result["rank"] == expected and result["registered_alias"] == (i == 0)
        assert all(hit["kind"] == "reference" and hit["verification"] == "source_backed" for hit in hits)
        assert ref["id"] not in str(probe) and rows[i]["question"] not in str(probe)
    first = refs[0]
    original = kb("read", first["id"], "--revision", first["revision"])["result"]["entries"][0]
    change = dict(id=first["id"], base_revision=first["revision"], change_id="boolq-full-passage",
                  candidate_revision="1", body=rows[0]["passage"])
    revise = ["revise", "--body-only"]
    review = call(owner, revise, canonical(change))["result"]
    assert review["body_changed"] and review["metadata_preserved"] and tree(store) == before
    current = call(owner, [*revise, "--apply"], canonical(change))["result"]["entries"][0]
    before = tree(store)
    assert call(owner, [*revise, "--apply"], canonical(change))["result"]["entries"] == [current]
    assert call(owner, ["verify-import", "--probe"], canonical(query))["result"]["state"] == "generation_changed"
    assert call(reader, ["read", first["id"], first["revision"]], accepted=(2,))["state"] == "review_required"
    latest = kb("read", first["id"], "--revision", current["revision"])["result"]["entries"][0]
    assert latest["meta"] == original["meta"] and latest["body"] == change["body"]
    assert kb("read", first["id"], "--revision", first["revision"])["result"]["entries"][0]["body"] == original["body"]
    assert tree(store) == before

    # Rows 8 and 902 have distinct questions about exactly the same source passage.
    pair = [row for row in rows if row["idx"] in (8, 902)]
    assert len(pair) == 2 and pair[0]["passage"] == pair[1]["passage"]
    source = new_root(out / "schema2")
    index = []
    for row, peer in zip(pair, reversed(pair)):
        key = f"boolq-{row['idx']}"
        stem = f"knowledge/boolq/{key}"
        index.append(dict(id=key, path=stem + ".md"))
        write_new(source, stem + ".md", row["passage"].encode())
        write_new(source, stem + ".json", canonical(dict(schema=2, id=key, title=row["question"],
                  summary=row["passage"], related_ids=[f"boolq-{peer['idx']}"])))
    save(source / "INDEX.json", dict(schema=2, entries=index))
    frozen = tree(source)
    migrate = ["migrate-v2", str(source), "--namespace", "superglue-boolq-validation",
               "--project", "boolq", "--change-id", "boolq-linked"]
    migrated = kb(*migrate)["result"]
    before = tree(store)
    assert kb(*migrate)["result"]["entries"] == migrated["entries"]
    mapping = migrated["mapping"]
    for old, new in mapping.items():
        item = kb("read", new)["result"]["entries"][0]
        peer, = item["meta"]["legacy"]["metadata"]["related_ids"]
        assert item["meta"]["related_ids"] == [mapping[peer]] and peer != old
    assert tree(source) == frozen and tree(store) == before
    package_path, target = out / "recovery", out / "restored"
    exported = kb("export-recovery", str(package_path))["result"]
    frozen = tree(package_path)
    verified = call(cli, ["verify-recovery", str(package_path)])["result"]
    restored = call(cli, ["restore-recovery", str(package_path), str(target)])["result"]
    assert exported["manifest_digest"] == verified["manifest_digest"] == restored["manifest_digest"]
    assert tree(package_path) == frozen and tree(target / "quarantine" / "store") == before == tree(store)
    restored_before = tree(target)
    copy_check = call(cli, ["verify-restored", str(target)])["result"]
    assert copy_check["verified"] and not copy_check["activated"] and copy_check["writes"] == 0
    assert copy_check["manifest_digest"] == verified["manifest_digest"] and tree(target) == restored_before
    result = dict(state="passed", release=release["release"], source_sha256=PIN, rows=[0, 1, 2, 8, 902],
                  reviewed_order_rejected=True, probe=probe, metadata_preserved=True,
                  migrated_relations=len(mapping), quarantine_store_files=len(before),
                  independently_verified_quarantine=True)
    save(out / "workflows.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
