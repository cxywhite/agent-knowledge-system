"""Opt-in offline retrieval trial, independent of the installed daily entry."""
import argparse
from pathlib import Path
import sys

if not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit("Use python -I -X utf8 -B scripts/trial.py")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_knowledge.records.service import Service
from agent_knowledge.search.caution import cautious, lines, replay, survey
from agent_knowledge.search.trace import unpack
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.storage.store import Store


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("mode", choices=("lookup", "aliases", "replay", "survey"))
    parser.add_argument("--root", type=Path)
    parser.add_argument("--start", type=int, default=0)
    args = parser.parse_args()
    try:
        if args.mode != "aliases" and args.start:
            raise ValueError()
        if args.mode == "survey":
            if args.root is not None:
                raise ValueError()
            cards, audit = unpack(lines(sys.stdin.buffer))
            result = dict(survey(cards), **audit)
        else:
            if args.root is None:
                raise ValueError()
            service = Service(Store(args.root))
            if args.mode == "lookup":
                result = cautious(service, sys.stdin.buffer.read(2049))
            elif args.mode == "aliases":
                result = replay(service, start=args.start)
            else:
                cases, audit = unpack(lines(sys.stdin.buffer))
                result = dict(replay(service, cases), **audit)
        wire = canonical(result) + b"\n"
        if len(wire) > 4096:
            sys.stdout.buffer.write(b'{"state":"budget_blocked"}\n')
            return 2
        sys.stdout.buffer.write(wire)
        return 2 if result.get("state") in {"incomplete", "review_required"} else 0
    except (KBError, ValueError, TypeError, OSError, KeyError, RecursionError) as exc:
        reason = getattr(exc, "code", None)
        if reason not in {"invalid_query", "incomplete", "check_labels", "changed_snapshot",
                          "bad_case", "repeated_case", "invalid_feedback", "batch_limit",
                          "duplicate_field", "empty_batch", "invalid_limit", "invalid_trace",
                          "invalid_audit_timestamp"}:
            reason = "invalid_or_unavailable"
        sys.stdout.buffer.write(canonical({"state": reason}) + b"\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
