"""Check one approved Issue by title or search an isolated JSON snapshot list."""
from argparse import ArgumentParser
from datetime import datetime, timezone
import json
from pathlib import Path
import sys


def _offline(event, args):
    if event.startswith(("socket.", "subprocess.")) or event == "os.system":
        raise RuntimeError("offline only")


def main():
    if not sys.flags.isolated or not sys.flags.dont_write_bytecode:
        raise SystemExit("Run with python -I -X utf8 -B")
    sys.addaudithook(_offline)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from agent_knowledge.integration.issue_contract import (
        FeedbackError, canonical, decode, require, unique,
    )
    from agent_knowledge.issue_neighbors import issue_neighbors
    from agent_knowledge.storage.safeio import KBError, check_local

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True,
                        help="Local UTF-8 JSON Issue or list of snapshots from one repository")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Single-source readback only")
    mode.add_argument("--title", help="Short approved search phrase")
    mode.add_argument("--stdin", action="store_true",
                      help="Read title, optional body and optional number as a JSON object")
    parser.add_argument("--before", help="Exclusive ISO timestamp with timezone, default now")
    args = parser.parse_args()
    if args.check and args.before is not None:
        parser.error("--check uses the source timestamp and current clock")

    try:
        path = check_local(args.source)
        cap = 8 * 1024 * 1024
        require(path.is_file() and path.stat().st_size <= cap, "invalid_source")
        with path.open("rb") as stream:
            raw = stream.read(cap + 1)
        require(len(raw) <= cap, "size_limit")
        source = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        issues = source if isinstance(source, list) else [source]
        now = datetime.now(timezone.utc).isoformat()
        if args.check:
            require(len(issues) == 1 and isinstance(issues[0], dict), "expected_one_issue")
            row = issues[0]
            stamp = row.get("updated_at", row.get("created_at"))
            query = {"title": row.get("title")}
            same_time = issue_neighbors(query, issues, stamp)
            own = issue_neighbors(dict(query, number=row.get("number")), issues, now)
            result = issue_neighbors(query, issues, now)
            require(same_time["eligible"] == own["eligible"] == 0, "filter_failed")
            require(result["state"] == "review" and
                    [c["number"] for c in result["candidates"]] == [row["number"]],
                    "readback_failed")
            report = dict(state="passed", number=row["number"], version=stamp,
                          equal_time_excluded=True, self_excluded=True,
                          readback_bytes=len(canonical(result)) + 1)
        else:
            query = decode(sys.stdin.buffer.read(32769)) if args.stdin else {"title": args.title}
            report = issue_neighbors(query, issues, now if args.before is None else args.before)
    except (FeedbackError, KBError) as exc:
        report = dict(state="error", code=exc.code)
    except (OSError, ValueError, RecursionError, OverflowError):
        report = dict(state="error", code="invalid_input")
    sys.stdout.buffer.write(canonical(report) + b"\n")
    return int(report["state"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
