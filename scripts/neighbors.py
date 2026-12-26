"""Read-only local CLI for explicit knowledge links."""
from argparse import ArgumentParser
from pathlib import Path
import sys


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -X utf8 -B")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from agent_knowledge.records.service import Service
    from agent_knowledge.search.neighbors import neighbors
    from agent_knowledge.storage.safeio import KBError, canonical
    from agent_knowledge.storage.store import Store

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("id")
    parser.add_argument("revision")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    try:
        service = Service(Store(args.root, read_only=True))
        view = neighbors(service, args.id, args.revision, limit=args.limit)
    except (KBError, OSError, ValueError, KeyError, TypeError, RuntimeError):
        sys.stdout.buffer.write(b'{"state":"unavailable"}\n')
        return 2
    sys.stdout.buffer.write(canonical(view) + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
