"""Replay a frozen offline fixture on stdin. Never open a live store.

Run separately for each split. Only counts, timings, opaque case IDs and
digests leave this program. Input must contain approved test projections.
"""
from pathlib import Path
import json
import re
import sys
import time

if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -X utf8 -B scripts/benchmark.py")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_knowledge.metrics.task_cost import summarize
from agent_knowledge.records.batch import unique
from agent_knowledge.records.model import valid_id
from agent_knowledge.search.evaluation import evaluate
from agent_knowledge.search.index import build_segment
from agent_knowledge.search.lookup import rank, experimental_rank
from agent_knowledge.storage.safeio import KBError, canonical, digest

LIMIT = 2 * 1024 * 1024


def check(ok):
    if not ok:
        raise ValueError("invalid_fixture")


def documents(rows):
    check(type(rows) is list and 0 < len(rows) <= 1000)
    by_id, projects, sources = {}, {}, {}
    for row in rows:
        check(type(row) is dict and set(row) == {"id", "revision", "title", "body", "aliases",
                                               "tags", "state", "project", "source", "split"})
        key = valid_id(row["id"])
        check(key not in by_id and row["split"] in ("dev", "holdout"))
        check(row["state"] in ("active", "denied", "stale", "disputed"))
        check(all(type(row[k]) is str and row[k].strip() for k in ("project", "source", "title", "body")))
        check(all(type(row[k]) is list and all(type(x) is str and x.strip() for x in row[k])
                  for k in ("tags", "aliases")))
        check(row["revision"] == digest(canonical({k: v for k, v in row.items() if k != "revision"})))
        check(projects.setdefault(row["project"], row["split"]) == row["split"])
        check(sources.setdefault(row["source"], row["split"]) == row["split"])
        by_id[key] = row
    return by_id


def run(raw, split, strategy="lexical"):
    check(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    check(type(obj) is dict and obj.get("schema") == "kb-benchmark/1")
    check(set(obj) in ({"schema", "documents", "cases"}, {"schema", "documents", "cases", "usage"}))
    check(split in ("dev", "holdout") and strategy in ("lexical", "experimental"))
    corpus = documents(obj["documents"])
    groups = {(r["project"], r["source"], r["split"]) for r in corpus.values()}
    cases = obj["cases"]
    check(type(cases) is list and 0 < len(cases) <= 2000)
    for case in cases:
        check(type(case) is dict and re.fullmatch(r"[a-z0-9-]{1,60}", case["case_id"]))
        group = (case["project"], case["source"], case["split"])
        check(group in groups)
        if case["expected"] is not None:
            ref = case["expected"]
            row = corpus[ref["id"]]
            check(ref["revision"] == row["revision"] and row["state"] == "active")
            check(group == (row["project"], row["source"], row["split"]))
    entries = [dict(id=r["id"], revision=r["revision"], body=r["body"], meta=dict(
        title=r["title"], question_aliases=r["aliases"], tags=r["tags"]))
        for r in corpus.values() if r["split"] == split]
    allowed = {(r["id"], r["revision"]) for r in entries if corpus[r["id"]]["state"] == "active"}
    start = time.perf_counter_ns()
    segments = [build_segment(entries)]
    build_ns = time.perf_counter_ns() - start
    scorer = rank if strategy == "lexical" else experimental_rank

    def lookup(query):
        rows = scorer(segments, allowed, query, limit=3)
        for hit in rows:
            check((hit["id"], hit["revision"]) in allowed)
            hit.update(lifecycle="active", disputed=False, has_conditions=False)
        return dict(state="review" if rows else "no_candidate", matches=rows,
                    reference_only=True, filtered=bool(query["must"]))

    scores = evaluate(cases, lookup, split=split)
    usage = None
    if "usage" in obj:
        data = obj["usage"]
        check(type(data) is dict and set(data) == {"split", "strategy", "tasks", "calls", "kind"})
        check(data["split"] == split and data["strategy"] == strategy)
        check(data["kind"] in ("synthetic", "observed"))
        usage = dict(kind=data["kind"], **summarize(data["tasks"], data["calls"]))
    return dict(schema="kb-results/1", split=split, strategy=strategy, candidates=3,
                fixture_sha256=digest(canonical({k: v for k, v in obj.items() if k != "usage"})),
                documents=len(entries), eligible=len(allowed), build_ns=build_ns, scores=scores, usage=usage)


def main():
    try:
        check(len(sys.argv) in (2, 3))
        data = run(sys.stdin.buffer.read(LIMIT+1), *sys.argv[1:])
        wire = canonical(data)
    except (ValueError, KeyError, TypeError, RecursionError, KBError, OverflowError):
        print('{"state":"invalid_fixture"}')
        return 2
    sys.stdout.buffer.write(wire + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
