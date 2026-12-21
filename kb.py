"""Run the source checkout without installing the package."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from agent_knowledge.cli.main import main

    raise SystemExit(main())
