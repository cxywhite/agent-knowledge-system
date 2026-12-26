"""Offline experiment on pinned BoolQ rows and archived project-link facts.

From repo: python -I -X utf8 -B scripts/check_hot_real.py --output hot-real-01
Omit --output for a read-only preflight. Each measurement starts cold.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
VALIDATION = ROOT.parent / "validation"
BOOLQ = "decision-v2/boolq-validation.jsonl"
LINKS = "project-links-01/project-links.json"
POLICY = "project-links-01/records/policy.json"
PINS = {
    BOOLQ: "0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9",
    LINKS: "af3b89618302429b525403686e5907d31ff515490b4958d1db49d872810df1ba",
    POLICY: "5085c377b14bc24e674c977952755ce7e73ca29bf6261932876cd4458b4377a0",
}
CODE = ("scripts/check_hot_real.py", "src/agent_knowledge/search/hot_cache.py")


def measure(views, entries, budget):
    """Encode actual in-memory frames. Separate oracle checks bounds and bytes."""
    from agent_knowledge.search.hot_cache import HotCache
    cache = HotCache(entries=entries, byte_limit=budget)
    # Independent insertion-ordered receiver for this isolated size comparison.
    # It never serves a caller. The sender already has the authorized projection.
    receiver = {}
    held = peak = high = hits = bypass = evictions = 0
    raw = framed = reused = 0
    hit_positions = []
    for position, view in enumerate(views, 1):
        item = cache.project(view)
        body = view.text.encode("utf-8")
        key = bytes.fromhex(item.tag)
        assert len(key) == 32 and item.body == body
        assert item.hit == (key in receiver)
        assert item.retained == (32 + len(body) <= budget)
        if item.hit:
            frame = b"R" + key
            hits += 1
            hit_positions.append(position)
            reused += len(body)
        elif item.retained:
            frame = b"D" + key + item.body
        else:
            frame = b"T" + item.body
            bypass += 1

        if frame[:1] == b"R":
            decoded = receiver.pop(frame[1:])
            receiver[frame[1:]] = decoded
        elif frame[:1] == b"D":
            decoded = frame[33:]
            receiver[frame[1:33]] = decoded
            held += 32 + len(decoded)
            while held > budget or len(receiver) > entries:
                held -= 32 + len(receiver.pop(next(iter(receiver))))
                evictions += 1
        else:
            decoded = frame[1:]
        assert decoded == body
        assert len(cache) == len(receiver) <= entries
        assert cache.retained_bytes == held <= budget
        peak = max(peak, held)
        high = max(high, len(cache))
        raw += len(body)
        framed += len(frame)
    assert framed == raw - reused + len(views) + 32 * (len(views) - bypass)
    return dict(entry_limit=entries, byte_limit=budget, peak_entries=high,
                peak_key_value_bytes=peak, hits=hits, hit_positions_1based=hit_positions,
                evictions=evictions, oversize=bypass, raw_bytes=raw, reused_bytes=reused,
                frame_overhead_bytes=framed - raw + reused, framed_bytes=framed,
                net_bytes=raw - framed, exact_roundtrips=len(views))


def manuals(report, docs):
    from agent_knowledge.search.hot_cache import HotCache, Visible
    from agent_knowledge.storage.safeio import canonical, digest
    from scripts.check_project_links import DOCS, links

    observed = [row for name in DOCS for row in links(name, docs[name])]
    assert observed == report["links"]
    # Same summary as check_project_links.archive. Use only the isolated
    # fixture's visible documents, never open paths found in a Markdown link.
    scope = digest(canonical([PINS[POLICY], PINS[LINKS], "manual-summary/1"]))
    heads = {}
    prior = {}
    revised = isolated = 0
    history = HotCache(entries=64, byte_limit=131072)
    snapshots = HotCache(entries=64, byte_limit=131072)

    def visible(name, snapshot):
        ref = heads[name]
        return Visible(snapshot, ref["id"], ref["revision"], docs[name][:600])

    previous = {}
    for stage in report["stages"]:
        heads.update(stage["entries"])
        for name, ref in stage["entries"].items():
            assert ref["state"] == "saved"
            item = history.project(visible(name, scope))
            assert not item.hit and item.retained
            if name in prior:
                old, tag = prior[name]
                assert old["id"] == ref["id"] and old["revision"] != ref["revision"]
                assert tag != item.tag
                revised += 1
            prior[name] = ref, item.tag
        # Compare actual catalog states as sets, not a user access trace.
        # The policy is constant. Only the visible revision manifest changes.
        snapshot = digest(canonical([scope, heads]))
        current = {}
        for name, ref in heads.items():
            item = snapshots.project(visible(name, snapshot))
            assert not item.hit and item.retained
            if name in previous and ref == previous[name][0]:
                assert item.tag != previous[name][1]
                isolated += 1
            current[name] = ref, item.tag
        previous = current
    assert heads == report["seeds"] and revised == report["counts"]["revisions"]
    assert len(history) == len(heads) + revised and len(snapshots) == len(heads) * len(report["stages"])
    assert isolated > 0 and revised > 0
    views = [visible(row["target"], snapshot) for row in observed]
    results = measure(views, 16, 32768)
    targets = len({row["target"] for row in observed})
    assert results["hits"] == len(views) - targets > 0
    return dict(occurrences=len(views), unique_targets=targets, documents=len(heads),
                summary="first 600 Unicode code points, same as check_project_links",
                changed_revision_misses=revised, same_revision_new_manifest_misses=isolated,
                catalog_stages=len(report["stages"]), links_in_archive_order=results,
                document_sha256=report["sha256"])


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use python -I -X utf8 -B without optimization")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="new directory name under validation")
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from agent_knowledge.search.hot_cache import Visible
    from agent_knowledge.storage.safeio import check_local, digest, new_root, read_bytes, write_new
    if args.output is not None:
        if not re.fullmatch(r"hot-real-(?:0[1-9]|[1-9][0-9]+)", args.output):
            parser.error("expected hot-real-NN")
        target = check_local(VALIDATION / args.output, must_exist=False)
        if target.exists():
            parser.error("output must be new")

    def verified(root, name, pin):
        raw = read_bytes(root, name)
        assert digest(raw) == pin, name
        return raw

    code = {name: digest(read_bytes(ROOT, name)) for name in CODE}
    inputs = {name: verified(VALIDATION, name, pin) for name, pin in PINS.items()}
    report = json.loads(inputs[LINKS])
    docs = {name: verified(ROOT, name, pin).decode("utf-8-sig")
            for name, pin in report["sha256"].items()}
    projects = manuals(report, docs)
    # Passage-only content identity. Questions, labels and answers are never reused.
    views = []
    for line in inputs[BOOLQ].splitlines():
        text = json.loads(line)["passage"]
        views.append(Visible(PINS[BOOLQ], "BoolQ/val.jsonl", digest(text.encode()), text))
    counts = Counter(view.text for view in views)
    assert len(views) == 3270
    runs = [measure(views, n, limit) for n, limit in
            ((16, 2048), (64, 65536), (512, 262144), (4096, 2097152))]
    assert runs[0]["oversize"] and runs[0]["evictions"]
    assert runs[-1]["hits"] == len(views) - len(counts) and not runs[-1]["evictions"]
    result = dict(
        schema="hot-real/1", experimental=True, python=sys.version.split()[0],
        source_sha256=PINS, code_sha256=code, project=projects,
        boolq=dict(split="SuperGLUE BoolQ validation, original file order, one pass per limit",
                   rows=len(views), unique_passages=len(counts),
                   repeated_groups=sum(n > 1 for n in counts.values()), runs=runs),
        accounting="UTF-8 body vs in-memory frames: D + 32-byte tag + body, R + tag, T + uncached body. One byte per marker. Positive net_bytes means fewer bytes.",
        limits=[
            "Corpus rows and link occurrences, not session activity or evidence of production hit rates.",
            "Each use still requires current authorized text, encoding and hashing. No source reads avoided.",
            "Frame boundaries and synchronized session assumed. No transport, metadata, Python overhead or runtime savings measured.",
            "Manifest isolation with one fixture policy. No actual ACL change, revocation or live authorization exercised.",
            "No answer quality, API token or billing measurements. No model calls or production integration.",
        ])
    for name, pin in PINS.items():
        verified(VALIDATION, name, pin)
    for name, pin in {**code, **report["sha256"]}.items():
        verified(ROOT, name, pin)
    result["inputs_unchanged"] = True
    if args.output is not None:
        raw = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode()
        out = new_root(target)
        write_new(out, "acceptance.json", raw)
        assert json.loads(read_bytes(out, "acceptance.json")) == result
    print(json.dumps(dict(
        output=args.output, rows=len(views), revised=projects["changed_revision_misses"],
        snapshots=projects["same_revision_new_manifest_misses"],
        runs=[{k: v for k, v in run.items() if k != "hit_positions_1based"}
              for run in [*runs, projects["links_in_archive_order"]]])))


if __name__ == "__main__":
    main()
