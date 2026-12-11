import argparse
import json
from pathlib import Path
import sys

from .planner import plan
from .runner import load_project, output_path, run_build, status


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in {"run", "status", "output", "order", "-h", "--help"}:
        argv.insert(0, "order")
    parser = argparse.ArgumentParser(description="Run and inspect declared local builds.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Build changed tasks and publish a complete result")
    run.add_argument("manifest", type=Path)
    run.add_argument("--force", action="store_true", help="Run every task without reusing results")
    run.add_argument("--timeout", type=float, default=60, help="Seconds allowed per task (default: 60)")
    inspect = commands.add_parser("status", help="Check whether current inputs have valid cached results")
    inspect.add_argument("manifest", type=Path)
    output = commands.add_parser("output", help="Print the path of a last published output")
    output.add_argument("manifest", type=Path)
    output.add_argument("task")
    output.add_argument("file")
    order = commands.add_parser("order", help="Validate a graph and print its stable order")
    order.add_argument("manifest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            result = run_build(args.manifest, force=args.force, timeout=args.timeout)
        elif args.command == "status":
            result = status(args.manifest)
        elif args.command == "output":
            print(output_path(args.manifest, args.task, args.file))
            return
        else:
            data = json.loads(args.manifest.read_bytes())
            has_commands = isinstance(data, dict) and isinstance(data.get("tasks"), list) and any(isinstance(task, dict) and "command" in task for task in data["tasks"])
            ordered = list(load_project(args.manifest).order) if has_commands else plan(data)
            result = {"order": ordered, "task_count": len(ordered)}
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f"buildtrace: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "buildtrace: interrupted; check published state before retrying\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
