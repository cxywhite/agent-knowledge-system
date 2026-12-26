"""Offline one-hop regression from real Markdown links and repeated BoolQ passages."""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import time


ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use python -I -X utf8 -B without optimization")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.check_real import PIN, call, digest, save, tree
    from agent_knowledge.storage.safeio import canonical, check_local, new_root
    from agent_knowledge.storage.store import Store
    from agent_knowledge.records.service import Service
    from agent_knowledge.search.pages import evidence_rows
    from agent_knowledge.search.neighbors import neighbors

    parser = ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = check_local(args.data).read_bytes()
    assert digest(raw) == PIN
    groups = defaultdict(dict)
    for line in raw.splitlines():
        row = json.loads(line)
        if len(row["passage"]) <= 5000 and len(row["question"]) <= 500:
            groups[row["passage"]].setdefault(row["question"].strip().casefold(), row)
    # Use complete repeated groups, retaining the original order and case.
    sample = [r for group in groups.values() if len(group) > 1 for r in group.values()][:64]
    assert len(sample) == 64
    docs = ["docs/agents.md", "docs/architecture.md", "docs/github-feedback.md",
            "docs/installed-capabilities.md", "docs/reference-nodes.md"]
    texts = {name: check_local(ROOT / name).read_bytes() for name in [*docs, "README.md"]}
    links = set(re.findall(r"\]\((docs/[a-z-]+\.md)\)", texts["README.md"].decode()))
    assert len(set(docs) & links) >= 2 and set(docs) - links, "need linked and unlinked manuals"
    target = check_local(args.output.absolute(), must_exist=False)
    assert not target.resolve().is_relative_to(ROOT)
    out = new_root(target)
    store = Store.create(out / "records", project="knowledge")
    writer = Service(store)

    def submit(rows, change):
        result = writer.submit_batch([dict(row, operation="submit", change_id=change,
                                           candidate_revision="1") for row in rows])
        return result["entries"]

    def document(name, related):
        body = texts[name].decode("utf-8-sig")
        return dict(body=body, meta=dict(title=body.splitlines()[0], summary=body[:600],
                                         kind="reference", related_ids=related))

    refs = submit([document(name, []) for name in docs], "project-documents")
    targets = [ref["id"] for name, ref in zip(docs, refs) if name in links]
    parent, = submit([document("README.md", targets)], "project-readme")
    rows, expected = [], defaultdict(set)
    for row in sample:
        passage = row["passage"]
        checksum = digest(passage.encode())
        meta = dict(title=row["question"], summary=passage[:1000], kind="reference",
                    evidence_refs=[dict(source_id="boolq-validation", id=checksum,
                                        summary=passage, agent_visible=True)])
        rows.append(dict(meta=meta, body=passage))
        if list(evidence_rows(meta)):
            expected[passage].add(len(rows)-1)
    records = submit(rows, "boolq-evidence")
    reader = Service(Store(store.root, read_only=True))
    before = tree(store.root)

    def check(ref, ids, reason):
        view = neighbors(reader, ref["id"], ref["revision"], limit=16)
        assert not view["more"] and len(canonical(view))+1 <= 4096
        assert {item["id"] for item in view["neighbors"]} == ids
        assert len(view["neighbors"]) == len(ids)
        assert all(item["via"] == [reason] and set(item) == {"id", "revision", "via"}
                   for item in view["neighbors"])
        return view

    forward = check(parent, set(targets), "out:related")
    for ref in refs:
        check(ref, {parent["id"]} if ref["id"] in targets else set(), "in:related")
    cli = ROOT / "scripts" / "neighbors.py"
    arguments = ["--root", str(store.root), parent["id"], parent["revision"]]
    assert call(cli, arguments) == forward
    short = call(cli, arguments + ["--limit", "1"])
    assert short["more"] and short["neighbors"] == forward["neighbors"][:1]
    checked, empty, timings = 0, 0, []
    for i, (ref, row) in enumerate(zip(records, sample)):
        ids = {records[j]["id"] for j in expected[row["passage"]] if j != i}
        start = time.perf_counter()
        check(ref, ids, "same_evidence")
        timings.append((time.perf_counter()-start)*1000)
        checked += len(ids)
        empty += int(not ids)
    assert checked > 0 and tree(store.root) == before
    report = dict(boolq_sha256=PIN, rows=[row["idx"] for row in sample],
                  documents={name: digest(data) for name, data in texts.items()},
                  forward=len(targets), reverse=len(targets), same_evidence_directed=checked,
                  no_visible_peer=empty, latency_ms=timings, read_only_unchanged=True,
                  truncated_cli_checked=True, seed=parent)
    save(out / "graph.json", report)
    print(json.dumps(dict(records=len(records), forward=len(targets), reverse=len(targets),
                          same_evidence_directed=checked, no_visible_peer=empty,
                          read_only_unchanged=True, median_ms=sorted(timings)[len(timings)//2])))


if __name__ == "__main__":
    main()
