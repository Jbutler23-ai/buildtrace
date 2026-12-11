"""Run declared tasks and publish a complete build through one state file."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import uuid

from .planner import plan


class BuildError(ValueError):
    pass


@dataclass(frozen=True)
class Task:
    name: str
    needs: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    command: tuple[str, ...]
    env: dict[str, str]


@dataclass(frozen=True)
class Project:
    manifest: Path
    root: Path
    raw_digest: str
    tasks: dict[str, Task]
    order: tuple[str, ...]


_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_VERSION = re.compile(r"[0-9a-f]{32}\Z")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_RESERVED_ENV = {"TMP", "TEMP", "TMPDIR", "HOME"}


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _relative_path(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\0" in value:
        raise BuildError("File paths must be nonempty relative paths with forward slashes")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or str(path) != value or any(part in {".", ".."} for part in path.parts):
        raise BuildError(f"Invalid relative path {value!r}")
    if any(part.casefold() == ".buildtrace" for part in path.parts):
        raise BuildError("Declared paths cannot use .buildtrace")
    return value


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def _safe_path(root: Path, relative: str) -> Path:
    current = root
    if _is_link(root):
        raise BuildError(f"Links are not supported here: {root}")
    for part in PurePosixPath(relative).parts:
        current = current / part
        if _is_link(current):
            raise BuildError(f"Links are not supported here: {current}")
    try:
        current.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise BuildError(f"Path leaves its directory: {relative}") from exc
    return current


def _list_paths(value: object, field: str, *, nonempty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or (nonempty and not value):
        raise BuildError(f"{field} must be {'a nonempty' if nonempty else 'a'} list")
    result = tuple(_relative_path(item) for item in value)
    if len(result) != len(set(item.casefold() for item in result)):
        raise BuildError(f"Repeated or case-conflicting paths in {field}")
    return result


def _token(argument: str) -> tuple[str, ...] | None:
    if argument == "{python}":
        return ("python",)
    if argument.startswith("{") and argument.endswith("}"):
        pieces = argument[1:-1].split(":")
        if len(pieces) == 2 and pieces[0] in {"input", "output"}:
            return tuple(pieces)
        if len(pieces) == 3 and pieces[0] == "dep":
            return tuple(pieces)
        raise BuildError(f"Unknown command placeholder {argument!r}")
    return None


def load_project(manifest: Path | str) -> Project:
    manifest = Path(manifest).absolute()
    if _is_link(manifest):
        raise BuildError("The manifest cannot be a link")
    root = manifest.parent.resolve()
    raw = manifest.read_bytes()
    if len(raw) > 4 * 1024 * 1024:
        raise BuildError("The manifest exceeds 4 MiB")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"tasks"} or not isinstance(data["tasks"], list):
        raise BuildError("Expected an object containing a tasks list")
    tasks: dict[str, Task] = {}
    output_owners: dict[str, str] = {}
    for item in data["tasks"]:
        if not isinstance(item, dict) or set(item) - {"name", "needs", "inputs", "outputs", "command", "env"}:
            raise BuildError("Unknown task fields")
        name = item.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise BuildError("Task names must start with a letter, digit or underscore and use only letters, digits, dots, dashes or underscores")
        if any(existing.casefold() == name.casefold() for existing in tasks):
            raise BuildError(f"Duplicate or case-conflicting task {name!r}")
        needs = item.get("needs", [])
        if not isinstance(needs, list) or any(not isinstance(x, str) for x in needs):
            raise BuildError(f"Dependencies for {name!r} must be a list of names")
        inputs = _list_paths(item.get("inputs", []), f"inputs for {name}")
        outputs = _list_paths(item.get("outputs"), f"outputs for {name}", nonempty=True)
        command = item.get("command")
        if not isinstance(command, list) or not command or any(not isinstance(x, str) or "\0" in x for x in command) or not command[0]:
            raise BuildError(f"Command for {name!r} must be a nonempty argv list")
        env = item.get("env", {})
        if not isinstance(env, dict) or any(not isinstance(k, str) or not _ENV_NAME.fullmatch(k) or not isinstance(v, str) or "\0" in v for k, v in env.items()):
            raise BuildError(f"Environment for {name!r} must contain string names and values")
        if any(key.upper() in _RESERVED_ENV for key in env):
            raise BuildError("TMP, TEMP, TMPDIR and HOME are reserved for task-local folders")
        if len(env) != len({key.casefold() for key in env}):
            raise BuildError("Environment names cannot differ only by case")
        for output in outputs:
            key = output.casefold()
            for existing, owner in output_owners.items():
                if key == existing or key.startswith(existing + "/") or existing.startswith(key + "/"):
                    raise BuildError(f"Output {output!r} conflicts with an output owned by {owner!r}")
            output_owners[key] = name
        tasks[name] = Task(name, tuple(needs), inputs, outputs, tuple(command), dict(env))
    order = plan({"tasks": [{"name": t.name, "needs": list(t.needs)} for t in tasks.values()]})
    for task in tasks.values():
        for argument in task.command:
            token = _token(argument)
            if token is None or token[0] == "python":
                continue
            if token[0] == "input" and token[1] not in task.inputs:
                raise BuildError(f"Task {task.name!r} uses an undeclared input {token[1]!r}")
            if token[0] == "output" and token[1] not in task.outputs:
                raise BuildError(f"Task {task.name!r} uses an undeclared output {token[1]!r}")
            if token[0] == "dep" and (token[1] not in task.needs or token[2] not in tasks[token[1]].outputs):
                raise BuildError(f"Task {task.name!r} uses an undeclared dependency output")
    return Project(manifest, root, _digest_bytes(raw), tasks, tuple(order))


def _store(root: Path, *, create: bool = False) -> Path:
    store = _safe_path(root, ".buildtrace")
    if create:
        store.mkdir(exist_ok=True)
    for child in ("versions", "staging"):
        path = _safe_path(store, child)
        if create:
            path.mkdir(exist_ok=True)
    return store


def _load_state(store: Path) -> dict:
    path = _safe_path(store, "state.json")
    if not path.exists():
        return {"schema": 1, "tasks": {}}
    state = json.loads(path.read_bytes())
    if not isinstance(state, dict) or set(state) != {"schema", "tasks"} or state["schema"] != 1 or not isinstance(state["tasks"], dict):
        raise BuildError("Invalid stored build state")
    for name, result in state["tasks"].items():
        if not isinstance(name, str) or not _NAME.fullmatch(name) or not isinstance(result, dict) or set(result) != {"fingerprint", "version", "outputs"}:
            raise BuildError("Invalid stored task result")
        if not isinstance(result["fingerprint"], str) or not _DIGEST.fullmatch(result["fingerprint"]) or not isinstance(result["version"], str) or not _VERSION.fullmatch(result["version"]):
            raise BuildError("Invalid stored result identity")
        if not isinstance(result["outputs"], dict) or not result["outputs"]:
            raise BuildError("Invalid stored output map")
        for output, digest in result["outputs"].items():
            _relative_path(output)
            if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                raise BuildError("Invalid stored output checksum")
    return state


def _version_file(store: Path, result: dict, name: str) -> Path:
    return _safe_path(store, f"versions/{result['version']}/{name}")


def _verify_result(store: Path, result: dict) -> bool:
    for name, expected in result["outputs"].items():
        path = _version_file(store, result, name)
        if not path.is_file() or _digest_file(path) != expected:
            return False
    return True


@contextmanager
def _writer_lock(store: Path):
    path = _safe_path(store, "writer.lock")
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise BuildError(f"Another build or a stale writer lock exists at {path}. Check that no build is running before removing it.") from exc
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps({"pid": os.getpid()}))
        yield
    finally:
        path.unlink(missing_ok=True)


def _source_hashes(project: Project) -> dict[str, str]:
    result = {}
    for name in sorted({name for task in project.tasks.values() for name in task.inputs}):
        path = _safe_path(project.root, name)
        if not path.is_file():
            raise BuildError(f"Declared input is not a regular file: {name}")
        result[name] = _digest_file(path)
    return result


def _base_environment(task: Task) -> dict[str, str]:
    environment = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C", "LC_ALL": "C", "TZ": "UTC", "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    for name in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT"):
        if name in os.environ:
            environment[name] = os.environ[name]
    environment.update(task.env)
    return environment


def _tool(task: Task, environment: dict[str, str]) -> tuple[str, dict[str, str]]:
    first = task.command[0]
    if first == "{python}":
        executable = sys.executable
    elif _token(first) is not None:
        raise BuildError("The executable must be a tool name, an absolute tool path or {python}")
    else:
        executable = shutil.which(first, path=environment["PATH"])
        if executable is None:
            raise BuildError(f"Executable not found: {first}")
    path = Path(executable).resolve()
    return str(path), {"path": str(path), "sha256": _digest_file(path), "python": sys.version if first == "{python}" else ""}


def _fingerprint(task: Task, sources: dict[str, str], dependencies: dict, tool: dict, environment: dict) -> str:
    return _digest_bytes(_json_bytes({
        "format": 1,
        "name": task.name,
        "command": task.command,
        "outputs": sorted(task.outputs),
        "inputs": {name: sources[name] for name in sorted(task.inputs)},
        "needs": {name: dependencies[name]["outputs"] for name in sorted(task.needs)},
        "tool": tool,
        "environment": environment,
    }))


def _copy_checked(source: Path, destination: Path, digest: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    if _digest_file(destination) != digest or _digest_file(source) != digest:
        raise BuildError(f"Input changed while it was copied: {source}")


def _tail(path: Path) -> str:
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 4096))
        return stream.read().decode("utf-8", errors="replace").strip()


def _output_hashes(directory: Path, expected: tuple[str, ...]) -> dict[str, str]:
    actual = set()
    for base, directories, filenames in os.walk(directory, followlinks=False):
        for name in directories + filenames:
            candidate = Path(base) / name
            if _is_link(candidate):
                raise BuildError(f"Task outputs cannot contain links: {candidate}")
        for name in filenames:
            candidate = Path(base) / name
            if not candidate.is_file():
                raise BuildError("Task outputs must be regular files")
            actual.add(candidate.relative_to(directory).as_posix())
    if actual != set(expected):
        raise BuildError(f"Task output set differs: missing {sorted(set(expected) - actual)}, undeclared {sorted(actual - set(expected))}")
    return {name: _digest_file(_safe_path(directory, name)) for name in sorted(expected)}


def _execute(project: Project, store: Path, task: Task, sources: dict, results: dict, executable: str, environment: dict, fingerprint: str, timeout: float) -> dict:
    version = uuid.uuid4().hex
    stage = _safe_path(store, f"staging/{version}")
    stage.mkdir()
    output_directory = stage / "outputs"
    output_directory.mkdir()
    try:
        for name in task.inputs:
            _copy_checked(_safe_path(project.root, name), _safe_path(stage, f"inputs/{name}"), sources[name])
        for dependency in task.needs:
            result = results[dependency]
            for name, digest in result["outputs"].items():
                _copy_checked(_version_file(store, result, name), _safe_path(stage, f"deps/{dependency}/{name}"), digest)
        for name in task.outputs:
            _safe_path(output_directory, name).parent.mkdir(parents=True, exist_ok=True)
        command = []
        for argument in task.command:
            token = _token(argument)
            if token is None:
                command.append(argument)
            elif token[0] == "python":
                command.append(sys.executable)
            elif token[0] == "input":
                command.append(str(_safe_path(stage, f"inputs/{token[1]}")))
            elif token[0] == "output":
                command.append(str(_safe_path(output_directory, token[1])))
            else:
                command.append(str(_safe_path(stage, f"deps/{token[1]}/{token[2]}")))
        command[0] = executable
        environment = dict(environment)
        for directory in ("tmp", "home"):
            (stage / directory).mkdir()
        environment.update({"TMP": str(stage / "tmp"), "TEMP": str(stage / "tmp"), "TMPDIR": str(stage / "tmp"), "HOME": str(stage / "home")})
        with (stage / "stdout.log").open("wb") as stdout, (stage / "stderr.log").open("wb") as stderr:
            try:
                completed = subprocess.run(command, cwd=stage, env=environment, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, timeout=timeout, check=False)
            except subprocess.TimeoutExpired as exc:
                raise BuildError(f"Task {task.name!r} exceeded its {timeout:g} second timeout") from exc
        if completed.returncode:
            detail = _tail(stage / "stderr.log") or _tail(stage / "stdout.log")
            raise BuildError(f"Task {task.name!r} exited with {completed.returncode}" + (f": {detail}" if detail else ""))
        hashes = _output_hashes(output_directory, task.outputs)
        destination = _safe_path(store, f"versions/{version}")
        os.replace(output_directory, destination)
        return {"fingerprint": fingerprint, "version": version, "outputs": hashes}
    finally:
        staging_root = (store / "staging").resolve()
        if stage.resolve().parent != staging_root:
            raise BuildError("Refusing to clean a staging directory outside the build store")
        shutil.rmtree(stage)


def _publish(store: Path, state: dict) -> None:
    temporary = _safe_path(store, f"state-{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(_json_bytes(state) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, _safe_path(store, "state.json"))
    finally:
        temporary.unlink(missing_ok=True)


def run_build(manifest: Path | str, *, force: bool = False, timeout: float = 60) -> dict:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise BuildError("Timeout must be a positive finite number")
    project = load_project(manifest)
    store = _store(project.root, create=True)
    with _writer_lock(store):
        old = _load_state(store)
        sources = _source_hashes(project)
        results = {}
        actions = []
        tool_identities = {}
        for name in project.order:
            task = project.tasks[name]
            environment = _base_environment(task)
            executable, tool = _tool(task, environment)
            tool_identities[name] = (tool, environment)
            fingerprint = _fingerprint(task, sources, results, tool, environment)
            previous = old["tasks"].get(name)
            valid = previous is not None and previous["fingerprint"] == fingerprint and set(previous["outputs"]) == set(task.outputs) and _verify_result(store, previous)
            if not force and valid:
                results[name] = previous
                actions.append({"task": name, "action": "reused", "reason": "inputs, definition and stored outputs match"})
                continue
            reason = "forced" if force else "no stored result" if previous is None else "definition or inputs changed" if previous["fingerprint"] != fingerprint else "stored outputs are missing or changed"
            results[name] = _execute(project, store, task, sources, results, executable, environment, fingerprint, timeout)
            actions.append({"task": name, "action": "built", "reason": reason})
        if _digest_bytes(project.manifest.read_bytes()) != project.raw_digest or _source_hashes(project) != sources:
            raise BuildError("Project inputs or manifest changed during the build; previous published results are unchanged")
        for name, (original_tool, original_environment) in tool_identities.items():
            environment = _base_environment(project.tasks[name])
            _, current_tool = _tool(project.tasks[name], environment)
            if current_tool != original_tool or environment != original_environment:
                raise BuildError("A build tool or its environment changed during the build; previous published results are unchanged")
        if any(not _verify_result(store, result) for result in results.values()):
            raise BuildError("Build output changed before publication; previous published results are unchanged")
        state = {"schema": 1, "tasks": results}
        if state != old:
            _publish(store, state)
        return {"tasks": actions, "built": sum(action["action"] == "built" for action in actions), "reused": sum(action["action"] == "reused" for action in actions), "state": str(store / "state.json")}


def status(manifest: Path | str) -> dict:
    project = load_project(manifest)
    store = _store(project.root)
    state = _load_state(store)
    sources = _source_hashes(project)
    results = {}
    items = []
    for name in project.order:
        task = project.tasks[name]
        previous = state["tasks"].get(name)
        reason = "no stored result"
        valid = False
        if previous is not None:
            if any(dependency not in results for dependency in task.needs):
                reason = "a dependency needs rebuilding"
            else:
                environment = _base_environment(task)
                _, tool = _tool(task, environment)
                fingerprint = _fingerprint(task, sources, results, tool, environment)
                if previous["fingerprint"] != fingerprint or set(previous["outputs"]) != set(task.outputs):
                    reason = "definition or inputs changed"
                elif not _verify_result(store, previous):
                    reason = "stored outputs are missing or changed"
                else:
                    valid = True
                    reason = "inputs, definition and stored outputs match"
                    results[name] = previous
        items.append({"task": name, "ready": valid, "reason": reason})
    return {"tasks": items, "complete": all(item["ready"] for item in items)}


def output_path(manifest: Path | str, task: str, output: str) -> Path:
    project = load_project(manifest)
    _relative_path(output)
    store = _store(project.root)
    state = _load_state(store)
    result = state["tasks"].get(task)
    if result is None or output not in result["outputs"]:
        raise BuildError("No such published output")
    if not _verify_result(store, result):
        raise BuildError("Published outputs are missing or changed")
    return _version_file(store, result, output)
