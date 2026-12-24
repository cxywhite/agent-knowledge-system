"""Offline validation from original, authorized feedback; never creates a remote issue."""
from argparse import ArgumentParser
from io import BytesIO
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]

def exercise(records, target):
    from agent_knowledge.integration.issue_contract import canonical, payload, payload_digest
    from agent_knowledge.integration.issue_cli import dispatch
    from agent_knowledge.integration.issue_service import Ledger
    from agent_knowledge.storage.safeio import new_root
    from hashlib import sha256

    root = new_root(target)
    ledger = Ledger(root)
    def snapshot():
        return {p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}
    results = []
    for source in records:
        value = dict(operation_id=str(uuid4()), title=source["title"], body=source["body"])
        wire = canonical(value)
        first = dispatch(["prepare"], BytesIO(wire), root, {})
        assert first["state"] == "prepared" and first["payload_sha256"] == payload_digest(value)
        before = snapshot()
        second = dispatch(["prepare"], BytesIO(wire), root, {})
        assert second == first and snapshot() == before
        state = dispatch(["status",value["operation_id"]], BytesIO(), root, {})
        assert state["state"] == "prepared"
        pieces, offset = [], 0
        while offset is not None:
            view = dispatch(["preview",value["operation_id"],str(offset)], BytesIO(), root, {})
            assert len(canonical(view))+1 <= 4096 and view["title"] == value["title"]
            assert view["offset"] == offset
            pieces.append(view["body"])
            offset = view["next_offset"]
        assert "".join(pieces) == payload(value)["body"]
        assert ledger.draft(value["operation_id"]) == value
        # A prepared draft has no remote operation, so query must remain local.
        state = dispatch(["query",value["operation_id"]], BytesIO(), root, {})
        assert state["state"] == "prepared" and snapshot() == before
        results.append(dict(operation_id=value["operation_id"],payload_sha256=first["payload_sha256"],
                            preview_pages=len(pieces),exact_body=True,repeated_prepare_unchanged=True))
    report=dict(state="passed",records=len(results),checks=results,remote_calls=0,
                not_exercised=["remote_issue_creation","post_timeout","authentication_failure",
                               "concurrent_same_operation","remote_reconciliation"])
    with (root/"validation.json").open("x",encoding="utf-8") as stream:
        json.dump(report,stream,indent=2)
    return report

def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use isolated Python with bytecode disabled")
    parser=ArgumentParser()
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    sys.path[:0]=[str(ROOT/"src"),str(ROOT)]
    from agent_knowledge.storage.safeio import check_local
    source=check_local(args.source)
    if source.stat().st_size>40000:
        raise SystemExit("source too large")
    row=json.loads(source.read_bytes())
    target=args.output.absolute()
    if target.resolve().is_relative_to(ROOT):
        raise SystemExit("Use an isolated output outside the source repository")
    observed={"network":0,"subprocess":0}
    def audit(event,values):
        if event.startswith("socket."):
            observed["network"]+=1
            raise RuntimeError("offline validation cannot use network")
        if event=="subprocess.Popen":
            observed["subprocess"]+=1
            raise RuntimeError("offline validation cannot run credential helpers")
    sys.addaudithook(audit)
    result=exercise([{"title":row["title"],"body":row["body"]}],target)
    assert not any(observed.values())
    print(json.dumps(dict(state=result["state"],records=result["records"],observed=observed,
                          preview_pages=result["checks"][0]["preview_pages"])))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
