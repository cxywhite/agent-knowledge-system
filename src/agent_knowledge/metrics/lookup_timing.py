"""Opt-in monotonic observations of the native lookup; never persist task data."""
import hashlib
import json
from time import perf_counter_ns


def checkpoint(timings, stage):
    if timings is not None:
        timings.append((stage, perf_counter_ns()))


def measure_lookup(root, raw, timings=None):
    from agent_knowledge.search.agent import run

    launcher_included = timings is not None
    if timings is None:
        timings = [("start", perf_counter_ns())]
    checkpoint(timings, "input_read")
    wire = run(raw, root=root, timings=timings)
    result = json.loads(wire)
    result_digest = hashlib.sha256(wire).hexdigest()
    checkpoint(timings, "diagnostic_summary")
    stages = {name: end - previous for (_, previous), (name, end)
              in zip(timings, timings[1:])}
    return dict(state="measured", local_only=True, reference_only=True,
                lookup_state=result["state"], matched_count=len(result.get("matches", [])),
                normal_result_sha256=result_digest, normal_response_bytes=len(wire),
                clock="perf_counter_ns", unit="ns", stages=stages,
                measured_total=timings[-1][1] - timings[0][1],
                intervals="sequential_nonoverlapping", launcher_included=launcher_included,
                excluded=["interpreter_startup", "diagnostic_serialization", "stdout_delivery"],
                overhead="measure_separately_against_normal_lookup")
