"""Validate a declared build graph and return a stable task order."""

import heapq


class PlanError(ValueError):
    pass


def plan(manifest: object) -> list[str]:
    if not isinstance(manifest, dict) or set(manifest) != {"tasks"}:
        raise PlanError("Expected an object containing only 'tasks'")
    tasks = manifest["tasks"]
    if not isinstance(tasks, list):
        raise PlanError("Tasks must be a list")

    dependencies: dict[str, set[str]] = {}
    for task in tasks:
        if not isinstance(task, dict) or set(task) - {"name", "needs"}:
            raise PlanError("Each task needs a name and an optional needs list")
        name = task.get("name")
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise PlanError("Task names must be nonempty strings without surrounding spaces")
        if name in dependencies:
            raise PlanError(f"Duplicate task {name!r}")
        needs = task.get("needs", [])
        if not isinstance(needs, list) or any(
            not isinstance(item, str) or not item.strip() or item != item.strip()
            for item in needs
        ):
            raise PlanError(f"Dependencies for {name!r} must be a list of names")
        if len(needs) != len(set(needs)):
            raise PlanError(f"Repeated dependency for {name!r}")
        dependencies[name] = set(needs)

    children: dict[str, list[str]] = {name: [] for name in dependencies}
    remaining = {name: len(needs) for name, needs in dependencies.items()}
    for name, needs in dependencies.items():
        missing = needs - dependencies.keys()
        if missing:
            raise PlanError(f"Unknown dependencies for {name!r}: {', '.join(sorted(missing))}")
        for dependency in needs:
            children[dependency].append(name)

    ready = [name for name, count in remaining.items() if count == 0]
    heapq.heapify(ready)
    ordered = []
    while ready:
        name = heapq.heappop(ready)
        ordered.append(name)
        for child in children[name]:
            remaining[child] -= 1
            if remaining[child] == 0:
                heapq.heappush(ready, child)

    if len(ordered) != len(dependencies):
        blocked = sorted(name for name, count in remaining.items() if count)
        raise PlanError(f"Dependency cycle blocks these tasks: {', '.join(blocked)}")
    return ordered
