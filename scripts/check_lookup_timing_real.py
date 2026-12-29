"""Compare native baseline and candidate readers on one retained real-data store."""
from argparse import ArgumentParser
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize
    parser = ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from scripts.check_real import PIN, call, digest, save, tree
    from scripts.build_reader import build
    from agent_knowledge.storage.safeio import canonical, check_local, new_root

    raw = check_local(args.data).read_bytes()
    assert digest(raw) == PIN
    originals = [json.loads(line) for line in raw.splitlines()]
    baseline = check_local(args.baseline).resolve()
    accepted = json.loads((baseline.parent.parent / "acceptance.json").read_text(encoding="utf-8"))
    assert accepted["source_sha256"] == PIN and accepted["verified"] == 60
    assert len(accepted["source_rows"]) == 60
    candidate = check_local(args.candidate, must_exist=False).resolve()
    assert candidate.parent == baseline.parent.parent
    out = check_local(args.output, must_exist=False).resolve()
    assert not out.is_relative_to(ROOT) and not candidate.is_relative_to(ROOT)
    out = new_root(out)
    manifest = {p.relative_to(ROOT / "src").as_posix(): digest(check_local(p).read_bytes())
                for p in (ROOT / "src/agent_knowledge").rglob("*.py")}
    release = build(ROOT / "src", candidate, manifest)
    store = baseline.parent.parent / "data/personal-kb"
    before = tree(store)
    rows = [row for row in originals if row["idx"] in accepted["source_rows"][:3]]
    samples = []
    for repetition in range(2):
        for row in rows:
            sample = dict(source_row=row["idx"], repetition=repetition)
            normal = None
            for name, entry, argv in (("baseline", baseline, []),
                                     ("candidate", candidate / "personal.py", []),
                                     ("diagnostic", candidate / "personal.py", ["lookup-timing"])):
                start = time.perf_counter_ns()
                result = call(entry, argv, canonical(dict(q=row["question"])))
                sample[name + "_end_to_end_ns"] = time.perf_counter_ns() - start
                if name == "diagnostic":
                    assert result["normal_result_sha256"] == digest(canonical(normal) + b"\n")
                    assert sum(result["stages"].values()) == result["measured_total"]
                    sample["diagnostic"] = result
                else:
                    result.pop("release", None); result.pop("trial_id", None)
                    if normal is None:
                        normal = result
                    else:
                        assert result == normal
            samples.append(sample)
            save(out / f"sample-{len(samples):02}.json", sample)
    assert tree(store) == before
    medians = {name: statistics.median(s[name + "_end_to_end_ns"] for s in samples)
               for name in ("baseline", "candidate", "diagnostic")}
    report = dict(state="passed", source_sha256=PIN, source_rows=[r["idx"] for r in rows],
        samples=samples, process_median_ns=medians, candidate=release,
        result_equality=True, store_unchanged=True,
        ordinary_delta_median_ns=statistics.median(s["candidate_end_to_end_ns"] - s["baseline_end_to_end_ns"] for s in samples),
        diagnostic_delta_median_ns=statistics.median(s["diagnostic_end_to_end_ns"] - s["candidate_end_to_end_ns"] for s in samples),
        conditions="Sequential new Python processes; baseline/candidate/diagnostic order; caches not cleared or controlled. No inference of a speedup or isolated instrumentation CPU cost.")
    save(out / "acceptance.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in ("samples", "candidate")}))


if __name__ == "__main__":
    main()
