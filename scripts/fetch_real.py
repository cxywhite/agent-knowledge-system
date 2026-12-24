"""Fetch the pinned, public BoolQ validation split into a new external file."""
from argparse import ArgumentParser
import hashlib
from io import BytesIO
from pathlib import Path
import sys
import urllib.request
from zipfile import ZipFile

URL = "https://dl.fbaipublicfiles.com/glue/superglue/data/v2/BoolQ.zip"
PIN = "0c86a5045886e5795fe9052003873f7d94b88ed3028a33007c51d99e44fd66d9"
ROOT = Path(__file__).resolve().parents[1]


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def main():
    require(sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize,
            "Use isolated, non-optimized Python with bytecode writes disabled")
    parser = ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "src"))
    from agent_knowledge.storage.safeio import check_local
    target = check_local(args.output.absolute(), must_exist=False)
    require(not target.resolve().is_relative_to(ROOT), "Output must be outside the source repository")
    require(not target.exists() and target.parent.is_dir(), "A new file in an existing directory is required")
    with urllib.request.urlopen(URL, timeout=60) as response:
        packed = response.read(32 * 1024 * 1024 + 1)
    require(len(packed) <= 32 * 1024 * 1024, "Public archive exceeds size limit")
    with ZipFile(BytesIO(packed)) as archive:
        info = archive.getinfo("BoolQ/val.jsonl")
        require(info.file_size <= 16 * 1024 * 1024, "Public split exceeds size limit")
        raw = archive.read(info)
    require(hashlib.sha256(raw).hexdigest() == PIN, "Public source digest mismatch")
    check_local(target, must_exist=False)
    with target.open("xb") as stream:
        stream.write(raw)
    require(hashlib.sha256(target.read_bytes()).hexdigest() == PIN, "Readback mismatch")
    print("BoolQ validation: verified public source, 3270 rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
