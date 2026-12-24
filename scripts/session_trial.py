"""Replay a frozen, artificial compaction policy without reading any conversation."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter_ns

if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.optimize:
    raise SystemExit("Use python -I -X utf8 -B scripts/session_trial.py")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.tasks.session_tree import Binding, Host, Frame, Note, SessionTree


CAPABILITIES = ("none", "post", "pre_post", "confirmed")
DISTANCES = (1, 4, 10, 24, 48)


def scenario(i):
    # The stub compactor keeps the group sizes and the last two turn deltas.
    # The overlap is supplied during a layout change and sometimes corrected.
    a, b, shared = 100 + i, 100 + i % 11, i % 35
    corrected = (i // 5 + i // 20) % 2
    first = (Note("group-a", a), Note("group-b", b), Note("overlap", shared),
             Note("adjust-layout", 1))
    frames = [Frame(1, first, True)]
    if corrected:
        shared += 5
        frames.append(Frame(2, (Note("overlap", shared, replaces=1),), True))
    for j in range(DISTANCES[i % 5]):
        notes = (Note("compare", 1),) if j == 1 else ()
        frames.append(Frame(len(frames) + 1, notes, True, 0.75 if j == 2 else None))
    answer = len(set(range(a)) | set(range(a - shared, a - shared + b)))
    return frames, answer, CAPABILITIES[(i // 5) % 4]


def replay(mode, i, frames, capability):
    binding = Binding(1, 2, 3, i + 1, 5, 6, 7, 1, 1, "codex")
    host = Host(binding, 0, 0, True, (), ())
    tree = None
    if mode != "baseline":
        tree = SessionTree(binding, lambda: host, synthetic=True, dynamic=mode == "dynamic")
    for frame in frames:
        host = replace(host, latest=frame.sequence, applied=frame.sequence)
        if tree:
            assert tree.ingest(frame) == "recorded"
    if tree and capability in ("pre_post", "confirmed"):
        stamp = tree.checkpoint()
        assert stamp == tree.checkpoint()
    short = (frames[0].notes[0], frames[0].notes[1])
    facts = {n.key: n.value for n in short}
    for frame in frames[-2:]:
        facts.update({n.key: n.value for n in frame.notes})
    runs = size = 0
    if tree:
        # A post-only notification may inspect the cursor but cannot confirm injection.
        host = replace(host, applied=None)
        if capability != "none":
            assert tree.inspect()["state"] == "not_applied"
        package = tree.recover()
        size = len(canonical(package))
        facts.update({n["key"]: n["value"] for n in package["leaves"]})
        runs = tree.inspect()["runs"]
        if capability == "confirmed":
            host = replace(host, applied=host.latest)
            assert tree.review(tree.checkpoint()) == "covered"
        else:
            assert tree.review(tree.checkpoint()) == "not_applied"
    answer = None
    if "overlap" in facts:
        answer = facts["group-a"] + facts["group-b"] - facts["overlap"]
    return answer, runs, size


def stops(dynamic):
    """An independent host watermark is advanced before the last event arrives."""
    results = Counter()
    for i in range(100):
        binding = Binding(1, 2, 3, i + 1, 5, 6, 7, 1, 1, "dsh")
        host = Host(binding, 12, 12, True, (), ())
        tree = SessionTree(binding, lambda: host, synthetic=True, dynamic=dynamic)
        for j in range(1, 13):
            tree.ingest(Frame(j, end_turn=True))
        stamp = tree.checkpoint()
        assert tree.review(stamp) == "covered"
        results["advance"] += 1
        host = replace(host, latest=13)
        assert tree.review(stamp, action="network") == "gap"
        results["gap"] += 1
        tree.ingest(Frame(13, (Note("offline", 1),)))
        assert tree.review(tree.checkpoint()) == "not_applied"
        host = replace(host, applied=13)
        assert tree.review(tree.checkpoint(), action="network") == "restricted"
        results["restricted"] += 1
        host = replace(host, pending=(i + 1,))
        assert tree.review(stamp) == "reconcile_only"
        results["reconcile_only"] += 1
    return results


def main():
    cases = [scenario(i) for i in range(100)]
    output = {"protocol": "session-synthetic-v1", "tasks": len(cases), "tokens": None,
              "model_calls": 0, "traces": digest(repr(cases).encode())}
    for mode in ("baseline", "fixed", "dynamic"):
        times = []
        counts, by_distance, by_capability = Counter(), Counter(), Counter()
        for i, (frames, expected, capability) in enumerate(cases):
            start = perf_counter_ns()
            result, runs, size = replay(mode, i, frames, capability)
            times.append((perf_counter_ns() - start) / 1000)
            counts["correct"] += result == expected
            counts["missing"] += result is None
            counts["incorrect"] += result is not None and result != expected
            counts["directory_refreshes"] += runs
            counts["recovery_bytes"] += size
            by_distance[str(DISTANCES[i % 5])] += result == expected
            by_capability[capability] += result == expected
        assert counts["correct"] == (20 if mode == "baseline" else 100)
        output[mode] = dict(counts, mean_us=round(mean(times), 1),
                            p95_us=round(sorted(times)[94], 1), distance=by_distance,
                            capabilities=by_capability,
                            controls=stops(mode == "dynamic") if mode != "baseline" else None)
    print(canonical(output).decode())


if __name__ == "__main__":
    main()
