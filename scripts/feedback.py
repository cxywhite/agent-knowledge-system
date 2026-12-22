"""Inspect one redacted feedback history on stdin. No external side effects."""
from pathlib import Path
import json
import sys


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode or len(sys.argv) != 1:
        raise SystemExit("Use python -I -X utf8 -B scripts/feedback.py")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from agent_knowledge.tasks.improvement import plan_improvement

    raw = sys.stdin.buffer.read(65537)
    try:
        if len(raw) > 65536:
            raise ValueError("size_limit")
        result = plan_improvement(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        print('{"status":"invalid_history"}')
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
