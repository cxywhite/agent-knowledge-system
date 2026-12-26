"""Archive a fixed set of repository manuals and verify their real inline links offline."""
from argparse import ArgumentParser
from itertools import combinations
import json
from pathlib import Path
import posixpath
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
VALIDATION = ROOT.parent / "validation"
DOCS = (
    "README.md", "CONTRIBUTING.md", "SECURITY.md",
    "docs/agents.md", "docs/architecture.md", "docs/installed-capabilities.md",
    "docs/github-feedback.md", "docs/import-verification.md", "docs/owner-import.md",
    "docs/reference-nodes.md", "docs/retrieval-trial.md", "docs/task-review.md",
    "docs/trace.md", "docs/nodes.md", "docs/graph-trial.md",
)
LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^()\s#]+\.md)(?:#[^()\s]*)?\)")


def links(name, text):
    """Only direct links among the selected manuals. Never open a link target."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = line.lstrip()[:3]
        if marker in ("~~~", "```"):
            if not fence or marker == fence:
                fence = None if fence else marker
        elif not fence:
            for match in LINK.finditer(re.sub(r"`[^`]*`", "", line)):
                href = match[1]
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), href))
                if target in DOCS and target != name:
                    yield dict(source=name, line=number, href=href, target=target)


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
        raise SystemExit("Use python -I -X utf8 -B without optimization")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--packaged", action="store_true")
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.check_real import tree
    from agent_knowledge.records.service import Service
    from agent_knowledge.search.agent import selected
    from agent_knowledge.search.neighbors import neighbors
    from agent_knowledge.storage.safeio import KBError, canonical, check_local, digest, new_root, write_new
    from agent_knowledge.storage.store import Store

    target = args.output.absolute()
    if target.parent == ROOT / ".." / "validation":
        target = VALIDATION / target.name
    if target.parent != VALIDATION or not re.fullmatch(r"project-links-(?:0[1-9]|[1-9]\d+)", target.name):
        parser.error("Use a new project-links-NN directory under " + str(VALIDATION))
    raw = {name: check_local(ROOT / name).read_bytes() for name in DOCS}
    bodies = {name: data.decode("utf-8-sig") for name, data in raw.items()}
    occurrences = [row for name, text in bodies.items() for row in links(name, text)]
    outgoing = {name: {r["target"] for r in occurrences if r["source"] == name} for name in DOCS}
    shared = [(a, b, sorted(outgoing[a] & outgoing[b])) for a, b in combinations(DOCS, 2)
              if len(outgoing[a] & outgoing[b]) >= 2]
    assert shared and any(a in outgoing[b] for a in DOCS for b in outgoing[a])
    assert sum(map(len, outgoing.values())) < len(occurrences), "need repeated links"
    assert len(outgoing["README.md"]) > 1

    out = new_root(target)
    if args.packaged:
        (out / "data").mkdir()
    store = Store.create(out / ("data/personal-kb" if args.packaged else "records"), project="knowledge")
    writer = Service(store)
    refs, active, history, stages = {}, set(), [], []

    def archive(change, names):
        requests = []
        for name in names:
            text = bodies[name]
            related = sorted(refs[t]["id"] for t in outgoing[name]) if name in refs else []
            meta = dict(title=text.splitlines()[0], summary=text[:600],
                        kind="reference", related_ids=related)
            request = dict(change_id=change, candidate_revision="1", operation="submit",
                           body=text, meta=meta)
            if name in refs:
                request.update(operation="revise", id=refs[name]["id"],
                               base_revision=refs[name]["revision"])
            requests.append(request)
        receipt = writer.submit_batch(requests)
        saved = dict(zip(names, receipt["entries"], strict=True))
        for name, ref in saved.items():
            assert ref["state"] == "saved"
            if name in refs:
                old = refs[name]
                assert ref["id"] == old["id"] and ref["revision"] != old["revision"]
                history.append((name, old))
                active.add(name)
            refs[name] = ref
        assert len({r["id"] for r in refs.values()}) == len(DOCS)

        before = tree(store.root)
        reader = Service(Store(store.root, read_only=True))
        for name, request in zip(names, requests, strict=True):
            ref = refs[name]
            entry, = reader.read(ref["id"], ref["revision"])["entries"]
            assert entry["body"] == bodies[name] and entry["revision"] == ref["revision"]
            assert entry["parent_revisions"] == ([request["base_revision"]] if name in active else [])
            assert sorted(entry["meta"]["related_ids"]) == request["meta"]["related_ids"]
        for name, old in history:
            try:
                neighbors(reader, old["id"], old["revision"])
            except KBError as exc:
                assert exc.code == "unavailable", (name, exc.code)
            else:
                raise AssertionError(("stale revision accepted", name))
            assert selected(reader, old["id"], old["revision"])["state"] == "review_required"

        edges = {(a, b) for a in active for b in outgoing[a]}
        truncated = []
        for name, ref in refs.items():
            expected = []
            for other, peer in refs.items():
                via = []
                if (other, name) in edges:
                    via.append("in:related")
                if (name, other) in edges:
                    via.append("out:related")
                if via:
                    expected.append(dict(id=peer["id"], revision=peer["revision"], via=via))
            expected.sort(key=lambda row: row["id"])
            assert len(expected) <= 16, ("sample exceeds full query limit", name)
            for limit in (16, 1):
                result = neighbors(reader, ref["id"], ref["revision"], limit=limit)
                assert len(canonical(result)) + 1 <= 4096
                assert result == dict(state="review", local_only=True, reference_only=True,
                                      neighbors=expected[:limit], more=len(expected) > limit), (change, name)
                if result["more"]:
                    truncated.append(name)
        assert tree(store.root) == before
        stages.append(dict(change=change, entries=saved, forward=len(edges), reverse=len(edges),
                           stale_rejected=len(history), truncated=truncated, read_only_unchanged=True))

    archive("manuals", DOCS)
    archive("readme-links", ["README.md"])
    archive("manual-links", [name for name in DOCS[1:] if outgoing[name]])
    assert stages[-1]["truncated"] and len(history) == len(active)
    assert all(check_local(ROOT / name).read_bytes() == data for name, data in raw.items())
    counts = dict(documents=len(refs), occurrences=len(occurrences), links=stages[-1]["forward"],
                  many_to_many=len(shared), revisions=len(history), truncated=len(stages[-1]["truncated"]))
    report = dict(counts=counts, sha256={name: digest(data) for name, data in raw.items()},
                  links=occurrences, many_to_many=shared, stages=stages, seeds=refs)
    if args.packaged:
        from scripts.build_reader import build
        from scripts.check_real import call
        folder = out / "local-daily-v4"
        src = ROOT / "src"
        manifest = {p.relative_to(src).as_posix(): digest(check_local(p).read_bytes())
                    for p in (src / "agent_knowledge").rglob("*.py")}
        before = tree(store.root)
        release = build(src, folder, manifest)
        personal = folder / "personal.py"
        assert "neighbors" in call(personal, ["version"])["features"]
        reader = Service(Store(store.root, read_only=True))
        for ref in refs.values():
            args_read = ["neighbors", ref["id"], ref["revision"]]
            assert call(personal, args_read) == neighbors(reader, *args_read[1:])
        for _, ref in history:
            denied = call(personal, ["neighbors", ref["id"], ref["revision"]], accepted=(2,))
            assert denied["state"] == "unavailable" and "neighbors" not in denied
        assert tree(store.root) == before
        report["packaged"] = dict(release=release["release"], current=len(refs),
                                  stale_rejected=len(history), unchanged=True)
    write_new(out, "project-links.json", json.dumps(report, indent=2).encode() + b"\n")
    print(json.dumps(dict(counts=counts, seed=refs["README.md"])))


if __name__ == "__main__":
    main()
