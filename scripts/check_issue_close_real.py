"""Offline closure checks using a retained real prepared plan; no remote writes.

The source is an authorized, read-only preparation from actual issue maintenance.
No GitHub state transitions, timestamps, authentication or network are simulated.
"""
from argparse import ArgumentParser
from io import BytesIO
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use isolated Python with bytecode disabled")
    parser = ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from agent_knowledge.integration.issue_closure import CloseLedger, validate_request
    from agent_knowledge.integration.issue_cli import dispatch
    from agent_knowledge.integration.issue_contract import FeedbackError, PREFIX, canonical, digest
    from agent_knowledge.integration.issue_transport import GitHub
    from agent_knowledge.storage.safeio import new_root, check_local

    raw = check_local(args.source).read_bytes()
    record = json.loads(raw)
    plan = record["plan"]
    request = validate_request(plan["request"])
    op = request["operation_id"]
    assert digest(canonical(plan)) == record["payload_sha256"]
    target = check_local(args.output, must_exist=False).resolve()
    if target.is_relative_to(ROOT):
        raise SystemExit("Use a fresh output outside the repository")
    root = new_root(target)
    ledger = CloseLedger(root)
    ledger.create(op + "/close-draft.json", record)
    def snapshot():
        return {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in root.rglob("*") if p.is_file()}
    before = snapshot()
    observed = dict(network=0, subprocess=0, api=0)
    def audit(event, values):
        if event.startswith("socket."):
            observed["network"] += 1
            raise RuntimeError("offline_check")
        if event == "subprocess.Popen":
            observed["subprocess"] += 1
            raise RuntimeError("offline_check")
    sys.addaudithook(audit)
    def no_api(*args):
        observed["api"] += 1
        raise AssertionError("No remote activity is permitted in these local checks")
    def rejected(fn, code):
        try:
            fn()
        except FeedbackError as error:
            assert error.code == code
        else:
            raise AssertionError("invalid action accepted")
    state = ledger.status(op)
    assert state["state"] == "close_prepared"
    assert ledger.prepare(request, no_api) == state
    assert ledger.query(op, no_api) == state
    assert dispatch(["close-status", op], BytesIO(), root, {}) == state
    pieces, offset = [], 0
    while offset is not None:
        page = dispatch(["close-preview", op, str(offset)], BytesIO(), root, {})
        assert len(canonical(page)) + 1 <= 4096 and page["payload_sha256"] == record["payload_sha256"]
        pieces.append(page["body"])
        offset = page["next_offset"]
    assert json.loads("".join(pieces)) == plan
    rejected(lambda: ledger.submit(op, "0" * 64, no_api), "review_digest_mismatch")
    rejected(lambda: validate_request(dict(request, number=True)), "invalid_number")
    rejected(lambda: validate_request(dict(request, resolution="")), "invalid_resolution")
    changed = dict(request, resolution=request["resolution"] + " Updated.")
    rejected(lambda: ledger.prepare(changed, no_api), "operation_conflict")
    api = GitHub({}, root)
    for method, path, data in (
        ("PATCH", PREFIX + "/issues/" + str(request["number"]), {"state": "open"}),
        ("PATCH", PREFIX + "/issues/" + str(request["number"]), {"state": "closed", "state_reason": "not_planned"}),
        ("PATCH", PREFIX + "/issues/" + str(request["number"]), dict(plan["patch"], title="changed")),
        ("DELETE", PREFIX + "/issues/" + str(request["number"]), None),
        ("PATCH", PREFIX + "/issues/0", plan["patch"]),
        ("PATCH", PREFIX + "/pulls/" + str(request["number"]), plan["patch"]),
    ):
        rejected(lambda: api(path, method, data), "unsupported_remote_action")
    assert snapshot() == before and not any(observed.values())
    result = dict(state="passed", source_sha256=digest(raw), number=request["number"],
                  preview_complete=True, repeated_prepare_unchanged=True, wrong_digest_rejected=True,
                  forbidden_mutations_rejected=6, observed=observed,
                  not_exercised=["remote_patch", "network_loss", "process_interruption", "concurrent_remote_edit"])
    with (root / "validation.json").open("xb") as stream:
        stream.write(canonical(result) + b"\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
