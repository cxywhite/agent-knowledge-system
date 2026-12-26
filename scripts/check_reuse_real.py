"""Offline real-source replay. Use python -I -X utf8 -B scripts/check_reuse_real.py
from repo. Add --output reuse-real-01 to retain the first acceptance record.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
VALIDATION = ROOT.parent / "validation"
BASE = "hot-real-01/acceptance.json"
BASE_PIN = "7d00f069514b39ee7c7cd26708197bec7ddc692c047ea041415cb13fe48d2514"
CODE = ("scripts/check_reuse_real.py", "src/agent_knowledge/search/reuse_policy.py",
        "scripts/check_project_links.py", "src/agent_knowledge/storage/safeio.py")


def pair(snapshot, entries, budget):
    from agent_knowledge.search.reuse_policy import ReusePolicy
    return tuple(ReusePolicy(side=side, snapshot=snapshot, entries=entries, byte_limit=budget)
                 for side in ("sender", "receiver"))


def verify_frame(endpoints, view):
    sender, receiver = endpoints
    frame = sender.encode(view)
    restored = receiver.decode(frame, snapshot=view.snapshot, source=view.source,
                               revision=view.revision)
    assert restored == view.text.encode() and sender.same_state(receiver)
    return frame


def measure(views, baseline):
    from agent_knowledge.search.reuse_policy import REF
    limit, budget = baseline["entry_limit"], baseline["byte_limit"]
    endpoints = pair(views[0].snapshot, limit, budget)
    sender, _ = endpoints
    refs = []
    raw = total = literal = repeated = peak = high = 0
    for pos, view in enumerate(views, 1):
        frame = verify_frame(endpoints, view)
        body = view.text.encode()
        assert len(sender) <= limit and sender.retained_bytes <= budget
        peak = max(peak, sender.retained_bytes)
        high = max(high, len(sender))
        raw += len(body)
        total += len(frame)
        if frame.startswith(REF):
            assert len(frame) in (2, 3) and len(frame) < len(body)
            refs.append([pos, int.from_bytes(frame[1:], "big")])
            repeated += len(body)
        else:
            assert frame == body
            literal += len(frame)
    assert [pos for pos, rank in refs] == baseline["hit_positions_1based"]
    assert raw == baseline["raw_bytes"] and repeated == baseline["reused_bytes"]
    assert peak == baseline["peak_key_value_bytes"] and high == baseline["peak_entries"]
    short = sum(rank < 256 for pos, rank in refs)
    cost = short * 2 + (len(refs) - short) * 3
    assert total == literal + cost and raw - total == repeated - cost
    return dict(entries=limit, byte_limit=budget, peak_entries=high, peak_key_value_bytes=peak,
                exact_frames_and_state_checks=len(views), raw_bytes=raw, literal_bytes=literal,
                refs_2_bytes=short, refs_3_bytes=len(refs) - short, reference_bytes=cost,
                references=len(refs), reused_bytes=repeated, framed_bytes=total,
                net_bytes=raw - total, old_net_bytes=baseline["net_bytes"],
                improvement_bytes=baseline["framed_bytes"] - total,
                position_1based_and_rank_0based=refs)


def project(archive, docs, baseline):
    from agent_knowledge.search.hot_cache import Visible
    from agent_knowledge.storage.safeio import canonical, digest
    from scripts.check_hot_real import PINS, POLICY, LINKS
    from scripts.check_project_links import DOCS, links
    listed = [row for name in DOCS for row in links(name, docs[name])]
    assert listed == archive["links"]
    scope = digest(canonical([PINS[POLICY], PINS[LINKS], "manual-summary/1"]))
    history = pair(scope, 64, 131072)
    heads = {}
    previous = None
    changed = separated = 0

    def visible(name, snapshot):
        ref = heads[name]
        return Visible(snapshot, ref["id"], ref["revision"], docs[name][:600])

    # Archive facts only. Keep revision and snapshot checks out of traffic totals.
    for stage in archive["stages"]:
        earlier = heads.copy()
        heads.update(stage["entries"])
        for name, ref in stage["entries"].items():
            view = visible(name, scope)
            assert verify_frame(history, view) == view.text.encode()
            if name in earlier:
                assert ref["id"] == earlier[name]["id"]
                assert ref["revision"] != earlier[name]["revision"]
                changed += 1
        snapshot = digest(canonical([scope, heads]))
        endpoints = pair(snapshot, 64, 131072)
        for name, ref in heads.items():
            view = visible(name, snapshot)
            if ref == earlier.get(name):
                # Check binding directly on real manifests, no fabricated frames.
                try:
                    previous[0].encode(view)
                except ValueError:
                    separated += 1
                else:
                    raise AssertionError("wrong snapshot accepted")
            assert verify_frame(endpoints, view) == view.text.encode()
        previous = endpoints
    assert heads == archive["seeds"] and len(history[0]) == len(heads) + changed
    assert changed == baseline["changed_revision_misses"] > 0
    assert separated == baseline["same_revision_new_manifest_misses"] > 0
    views = [visible(row["target"], snapshot) for row in listed]
    return dict(revised_literals=changed, wrong_snapshot_rejections=separated,
                summaries="archived first 600 code points, original link order",
                links=measure(views, baseline["links_in_archive_order"]))


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use python -I -X utf8 -B without optimization")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", choices=["reuse-real-01"])
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from agent_knowledge.search.hot_cache import Visible
    from agent_knowledge.storage.safeio import check_local, digest, new_root, read_bytes, write_new
    from scripts.check_hot_real import BOOLQ, LINKS, PINS
    if args.output:
        target = check_local(VALIDATION / args.output, must_exist=False)
        if target.exists():
            parser.error("acceptance directory already exists")

    def verified(root, pins):
        data = {name: read_bytes(root, name) for name in pins}
        assert all(digest(data[name]) == pin for name, pin in pins.items())
        return data

    sources = {BASE: BASE_PIN, **PINS}
    inputs = verified(VALIDATION, sources)
    old = json.loads(inputs[BASE])
    assert old["source_sha256"] == PINS and old["inputs_unchanged"]
    code = {**old["code_sha256"], **{name: digest(read_bytes(ROOT, name)) for name in CODE}}
    verified(ROOT, code)
    docs_pin = old["project"]["document_sha256"]
    docs = {k: v.decode("utf-8-sig") for k, v in verified(ROOT, docs_pin).items()}
    archive = json.loads(inputs[LINKS])
    assert archive["sha256"] == docs_pin
    manuals = project(archive, docs, old["project"])
    views = []
    for line in inputs[BOOLQ].splitlines():
        body = json.loads(line)["passage"]
        views.append(Visible(PINS[BOOLQ], "BoolQ/val.jsonl", digest(body.encode()), body))
    assert len(views) == old["boolq"]["rows"] == 3270
    runs = [measure(views, run) for run in old["boolq"]["runs"]]
    result = dict(
        schema="reuse-real/1", python=sys.version.split()[0], offline_only=True,
        source_sha256=sources, code_sha256=code, document_sha256=docs_pin,
        boolq=runs, project=manuals,
        method=[
            "Pinned BoolQ validation passages and archived link targets in file order. Each bound starts cold.",
            "Exact UTF-8 literals. References use FF and one or two big-endian bytes for zero-based most recent rank.",
            "Net = all raw UTF-8 bytes minus all literals and complete reference frames. Local keys never transmitted.",
            "Same hits, peak key/value bytes and original order as hot-real-01. Capacity runs are alternatives.",
            "Revision and manifest assertions are separate from replay totals. These are not user activity traces.",
        ],
        requirements=[
            "Existing independent frames, authorized source and immutable revision known at both ends. No extra sync messages modeled.",
            "One reader, session, policy snapshot, projection format, cache limits and order. Never mix with prior encoding or binary payloads.",
            "Use fresh paired state after changes, gaps, reordering or failures. A rank cannot detect arbitrary divergence.",
            "One fixture policy, no live revocation or transport test. No API token, CPU, memory overhead or cost savings measured.",
        ])
    verified(VALIDATION, sources)
    verified(ROOT, {**code, **docs_pin})
    result["inputs_unchanged"] = True
    if args.output:
        raw = (json.dumps(result, indent=2) + "\n").encode()
        out = new_root(target)
        write_new(out, "acceptance.json", raw)
        assert json.loads(read_bytes(out, "acceptance.json")) == result
    print(json.dumps(dict(output=args.output, revised=manuals["revised_literals"],
                          isolated=manuals["wrong_snapshot_rejections"],
                          runs=[{k: v for k, v in row.items() if not isinstance(v, list)}
                                for row in [*runs, manuals["links"]]])))


if __name__ == "__main__":
    main()
