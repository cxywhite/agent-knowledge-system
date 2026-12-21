"""Run offline tests and import every package module from this checkout."""
import importlib
import pkgutil
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use python -I -X utf8 -B scripts/check.py")
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    import agent_knowledge
    for info in pkgutil.walk_packages(agent_knowledge.__path__, agent_knowledge.__name__ + "."):
        module = importlib.import_module(info.name)
        if not Path(module.__file__).resolve().is_relative_to(ROOT / "src"):
            raise RuntimeError("unexpected import location")
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    if not suite.countTestCases():
        raise SystemExit("No tests discovered")
    result = unittest.TextTestRunner().run(suite)
    return int(not result.wasSuccessful() or bool(result.skipped))


if __name__ == "__main__":
    raise SystemExit(main())
