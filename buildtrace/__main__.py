import argparse
import json
from pathlib import Path

from .planner import plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Print the task order for a declared build graph.")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        order = plan(manifest)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f"buildtrace: {exc}\n")
    print(json.dumps({"order": order, "task_count": len(order)}, indent=2))


if __name__ == "__main__":
    main()
