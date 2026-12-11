"""Compare incremental discovery with new builds and an independent small model."""

import json
from pathlib import Path
import random
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buildtrace import BuildError, output_path, run_build, status


SOURCE = Path(__file__).resolve().parents[1] / "examples/discovery"
PARTS = ("parts/blue.txt", "parts/green.txt")


def copy_project(source, destination):
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns(".buildtrace", "__pycache__"))


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def read_if_present(path):
    return path.read_bytes() if path.is_file() else None


def reference(project, revision):
    """Model the example without calling any runner hash or graph functions."""
    manifest = json.loads((project / "build.json").read_text(encoding="utf-8"))
    task = manifest["tasks"][0]
    selected_name = (project / "selection.txt").read_text(encoding="utf-8").strip()
    selected = read_if_present(project / selected_name)
    override = read_if_present(project / "override.txt")
    value = override if override is not None else selected
    normalized = "MISSING" if value is None else value.decode("utf-8").strip().upper()
    chosen = f"{task['env']['REPORT_PREFIX']} v{revision}: {normalized}\n".encode("utf-8")
    report = b"Generated catalog\n" + chosen
    # This key describes only what the task reads or probes. It deliberately
    # excludes the other candidate's contents, even though that file is staged.
    key = (
        (project / "choose.py").read_bytes(),
        (project / "selection.txt").read_bytes(),
        selected_name,
        selected,
        override,
        task["env"]["REPORT_PREFIX"],
    )
    return chosen, report, key


def check_history(root, seed):
    project = root / f"incremental-{seed}"
    copy_project(SOURCE, project)
    manifest = project / "build.json"
    rng = random.Random(seed)
    revision = 1
    previous_key = None
    previous_chosen = None
    totals = {"states": 0, "output_comparisons": 0, "reuse_checks": 0, "failure_checks": 0}
    events = [
        "initial", "unused_edit", "selected_edit", "same_output_edit",
        "switch_selection", "override_appears", "selected_edit",
        "override_edit", "override_disappears", "selected_disappears",
        "selected_reappears", "tool_edit", "environment_edit",
        "corrupt_choose", "corrupt_package", "unused_edit",
    ]
    for index, event in enumerate(events):
        selected = (project / "selection.txt").read_text(encoding="utf-8").strip()
        other = next(name for name in PARTS if name != selected)
        if event in {"unused_edit", "selected_edit"}:
            name = other if event == "unused_edit" else selected
            write(project / name, f"part-{rng.randrange(1_000_000)}\n")
        elif event == "same_output_edit":
            text = (project / selected).read_text(encoding="utf-8")
            write(project / selected, " \n" + text.lower().strip() + "  \n")
        elif event == "switch_selection":
            write(project / "selection.txt", other + "\n")
        elif event in {"override_appears", "override_edit"}:
            write(project / "override.txt", f"override-{rng.randrange(1_000_000)}\n")
        elif event == "override_disappears":
            (project / "override.txt").unlink()
        elif event == "selected_disappears":
            (project / selected).unlink()
        elif event == "selected_reappears":
            write(project / selected, f"returned-{rng.randrange(1_000_000)}\n")
        elif event == "tool_edit":
            revision += 1
            path = project / "choose.py"
            write(path, path.read_text(encoding="utf-8").replace("TOOL_REVISION = 1", f"TOOL_REVISION = {revision}"))
        elif event == "environment_edit":
            data = json.loads(manifest.read_bytes())
            data["tasks"][0]["env"]["REPORT_PREFIX"] = f"Set-{rng.randrange(1_000_000)}"
            write(manifest, json.dumps(data))
        elif event == "corrupt_choose":
            output_path(manifest, "choose", "selected.txt").write_bytes(b"changed stored result\n")
        elif event == "corrupt_package":
            output_path(manifest, "package", "report.txt").write_bytes(b"changed stored report\n")

        expected_chosen, expected_report, key = reference(project, revision)
        expected_built = set()
        if previous_key != key or event == "corrupt_choose":
            expected_built.add("choose")
        if previous_chosen != expected_chosen or event == "corrupt_package":
            expected_built.add("package")
        result = run_build(manifest)
        actual_built = {item["task"] for item in result["tasks"] if item["action"] == "built"}
        assert actual_built == expected_built, (seed, event, actual_built, expected_built)
        observed = {
            "selected": output_path(manifest, "choose", "selected.txt").read_bytes(),
            "report": output_path(manifest, "package", "report.txt").read_bytes(),
        }
        assert observed == {"selected": expected_chosen, "report": expected_report}, (seed, event, observed)

        # Each reference build starts without state or cached outputs, rather
        # than trusting the incremental runner's force flag to clear its state.
        fresh = root / f"fresh-{seed}-{index}"
        copy_project(project, fresh)
        fresh_manifest = fresh / "build.json"
        fresh_result = run_build(fresh_manifest)
        assert fresh_result["built"] == 2 and fresh_result["reused"] == 0
        assert output_path(fresh_manifest, "choose", "selected.txt").read_bytes() == observed["selected"]
        assert output_path(fresh_manifest, "package", "report.txt").read_bytes() == observed["report"]
        assert status(manifest)["complete"], (seed, event, "not ready after build")
        repeat = run_build(manifest)
        assert repeat["built"] == 0 and repeat["reused"] == 2, (seed, event, repeat)
        previous_key, previous_chosen = key, expected_chosen
        totals["states"] += 1
        totals["output_comparisons"] += 4
        totals["reuse_checks"] += 2

    # A failed command must leave the old publication byte-for-byte intact.
    saved_manifest = manifest.read_bytes()
    saved_state = (project / ".buildtrace/state.json").read_bytes()
    saved_report = output_path(manifest, "package", "report.txt").read_bytes()
    data = json.loads(saved_manifest)
    data["tasks"][0]["command"] = ["{python}", "-c", "raise SystemExit(13)", "{inputs}", "{depfile}"]
    write(manifest, json.dumps(data))
    try:
        run_build(manifest)
    except BuildError:
        pass
    else:
        raise AssertionError("Failed build was accepted")
    assert (project / ".buildtrace/state.json").read_bytes() == saved_state
    assert output_path(manifest, "package", "report.txt").read_bytes() == saved_report
    manifest.write_bytes(saved_manifest)
    assert run_build(manifest)["built"] == 0
    totals["failure_checks"] += 1
    return totals


def main():
    totals = {"states": 0, "output_comparisons": 0, "reuse_checks": 0, "failure_checks": 0}
    seeds = (7, 29, 101)
    with tempfile.TemporaryDirectory(prefix="buildtrace-discovery-check-") as temporary:
        for seed in seeds:
            result = check_history(Path(temporary), seed)
            for key, value in result.items():
                totals[key] += value
    print(json.dumps({"seeds": list(seeds), **totals, "fresh_builds_match": True}, indent=2))


if __name__ == "__main__":
    main()
