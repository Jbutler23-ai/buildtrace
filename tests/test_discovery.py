import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from buildtrace import BuildError, load_project, output_path, run_build, status
from buildtrace import runner


TOOL = '''from pathlib import Path
import json
import sys
inputs, report, output = map(Path, sys.argv[1:4])
selected = (inputs / "selector.txt").read_text(encoding="utf-8").strip()
reads, missing = [], []
parts = []
for name in [selected, "optional.txt"]:
    source = inputs / name
    if source.exists():
        reads.append(name)
        parts.append(source.read_text(encoding="utf-8"))
    else:
        missing.append(name)
        parts.append("missing:" + name)
output.write_text("|".join(parts), encoding="utf-8")
report.write_text(json.dumps({"reads": reads, "missing": missing}), encoding="utf-8")
'''


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="buildtrace-discovery-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.manifest = self.root / "build.json"
        for name, text in {"tool.py": TOOL, "selector.txt": "a.txt", "a.txt": "alpha", "b.txt": "beta"}.items():
            (self.root / name).write_text(text, encoding="utf-8")
        self.data = {"tasks": [{
            "name": "select", "inputs": ["tool.py", "selector.txt"],
            "discover": ["a.txt", "b.txt", "optional.txt"], "outputs": ["selected.txt"],
            "command": ["{python}", "{input:tool.py}", "{inputs}", "{depfile}", "{output:selected.txt}"],
        }]}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps(self.data), encoding="utf-8")

    def state(self):
        return (self.root / ".buildtrace/state.json").read_bytes()

    def output(self):
        return output_path(self.manifest, "select", "selected.txt").read_text(encoding="utf-8")

    def intercept_command(self, callback):
        actual = runner.subprocess.run

        def execute(*args, **kwargs):
            result = actual(*args, **kwargs)
            callback(Path(kwargs["cwd"]))
            return result

        return patch.object(runner.subprocess, "run", side_effect=execute)

    def test_first_build_records_reads_and_absence_then_reuses(self):
        self.assertEqual(run_build(self.manifest)["built"], 1)
        state = json.loads(self.state())
        self.assertEqual(state["schema"], 2)
        observed = state["tasks"]["select"]["observed"]
        self.assertEqual(set(observed), {"a.txt", "optional.txt"})
        self.assertIsNone(observed["optional.txt"])
        self.assertEqual(len(observed["a.txt"]), 64)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")
        self.assertTrue(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["reused"], 1)

    def test_unused_file_edits_deletion_and_creation_do_not_rebuild(self):
        run_build(self.manifest)
        before = self.state()
        for change in ("edited", None, "back"):
            with self.subTest(change=change):
                path = self.root / "b.txt"
                path.unlink() if change is None else path.write_text(change, encoding="utf-8")
                self.assertTrue(status(self.manifest)["complete"])
                self.assertEqual(run_build(self.manifest)["reused"], 1)
                self.assertEqual(self.state(), before)

    def test_selected_read_change_delete_and_return_rebuild(self):
        run_build(self.manifest)
        for content, expected in (("new", "new"), (None, "missing:a.txt"), ("back", "back")):
            with self.subTest(content=content):
                source = self.root / "a.txt"
                source.unlink() if content is None else source.write_text(content, encoding="utf-8")
                self.assertFalse(status(self.manifest)["complete"])
                self.assertEqual(run_build(self.manifest)["built"], 1)
                self.assertEqual(self.output(), expected + "|missing:optional.txt")

    def test_missing_probe_appearance_and_disappearance_rebuild(self):
        run_build(self.manifest)
        (self.root / "optional.txt").write_text("override", encoding="utf-8")
        self.assertFalse(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "alpha|override")
        (self.root / "optional.txt").unlink()
        self.assertFalse(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")

    def test_selector_change_replaces_observed_dependency(self):
        run_build(self.manifest)
        (self.root / "selector.txt").write_text("b.txt", encoding="utf-8")
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "beta|missing:optional.txt")
        observed = json.loads(self.state())["tasks"]["select"]["observed"]
        self.assertEqual(set(observed), {"b.txt", "optional.txt"})
        (self.root / "a.txt").write_text("old choice changed", encoding="utf-8")
        self.assertEqual(run_build(self.manifest)["reused"], 1)

    def test_pool_change_invalidates_even_with_same_observations(self):
        run_build(self.manifest)
        self.data["tasks"][0]["discover"].append("future.txt")
        self.save()
        self.assertFalse(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")

    def test_observed_edit_during_task_does_not_publish(self):
        run_build(self.manifest)
        before = self.state()
        with self.intercept_command(lambda stage: (self.root / "a.txt").write_text("raced", encoding="utf-8")):
            with self.assertRaisesRegex(BuildError, "discovered input changed"):
                run_build(self.manifest, force=True)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")

    def test_observed_missing_file_created_during_task_does_not_publish(self):
        run_build(self.manifest)
        before = self.state()
        with self.intercept_command(lambda stage: (self.root / "optional.txt").write_text("appeared", encoding="utf-8")):
            with self.assertRaisesRegex(BuildError, "discovered input changed"):
                run_build(self.manifest, force=True)
        self.assertEqual(self.state(), before)

    def test_unobserved_edit_during_task_can_publish(self):
        with self.intercept_command(lambda stage: (self.root / "b.txt").write_text("changed", encoding="utf-8")):
            self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")

    def test_input_copy_tampering_cannot_publish(self):
        run_build(self.manifest)
        before = self.state()
        for name in ("a.txt", "optional.txt", "selector.txt"):
            with self.subTest(name=name):
                with self.intercept_command(lambda stage: (stage / "inputs" / name).write_text("changed", encoding="utf-8")):
                    with self.assertRaisesRegex(BuildError, "copy changed"):
                        run_build(self.manifest, force=True)
                self.assertEqual(self.state(), before)

    def test_malformed_reports_preserve_previous_build(self):
        run_build(self.manifest)
        before = self.state()
        reports = [
            "not JSON", "[]", '{"reads":[],"reads":[],"missing":[]}',
            {"reads": [], "missing": [], "extra": []}, {"reads": "a.txt", "missing": []},
            {"reads": [False], "missing": []}, {"reads": ["../a.txt"], "missing": []},
            {"reads": ["a.txt", "a.txt"], "missing": []},
            {"reads": ["a.txt", "A.txt"], "missing": []},
            {"reads": ["a.txt"], "missing": ["a.txt"]},
            {"reads": ["optional.txt"], "missing": []},
            {"reads": [], "missing": ["a.txt"]},
            {"reads": ["unlisted.txt"], "missing": []},
            {"reads": ["selector.txt"], "missing": []},
            " " * (1024 * 1024 + 1),
        ]
        for report in reports:
            with self.subTest(report=str(report)[:90]):
                raw = report if isinstance(report, str) else json.dumps(report)
                with self.intercept_command(lambda stage: (stage / "depfile.json").write_text(raw, encoding="utf-8")):
                    with self.assertRaises(BuildError):
                        run_build(self.manifest, force=True)
                self.assertEqual(self.state(), before)
                self.assertFalse((self.root / ".buildtrace/writer.lock").exists())

    def test_missing_report_does_not_publish(self):
        with self.intercept_command(lambda stage: (stage / "depfile.json").unlink()):
            with self.assertRaisesRegex(BuildError, "dependency report"):
                run_build(self.manifest)
        self.assertFalse((self.root / ".buildtrace/state.json").exists())

    def test_all_candidates_absent_have_a_real_input_root(self):
        (self.root / "a.txt").unlink()
        (self.root / "b.txt").unlink()
        run_build(self.manifest)
        self.assertEqual(self.output(), "missing:a.txt|missing:optional.txt")
        self.assertEqual(run_build(self.manifest)["reused"], 1)

    def test_corrupt_output_is_rebuilt(self):
        run_build(self.manifest)
        output_path(self.manifest, "select", "selected.txt").write_text("broken", encoding="utf-8")
        self.assertFalse(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(self.output(), "alpha|missing:optional.txt")

    def test_old_state_can_be_read_but_rebuilds_before_upgrade(self):
        run_build(self.manifest)
        old = json.loads(self.state())
        old["schema"] = 1
        for result in old["tasks"].values():
            result.pop("observed")
        (self.root / ".buildtrace/state.json").write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(self.output(), "alpha|missing:optional.txt")
        self.assertFalse(status(self.manifest)["complete"])
        self.assertEqual(run_build(self.manifest)["built"], 1)
        self.assertEqual(json.loads(self.state())["schema"], 2)

    def test_invalid_stored_observations_are_rejected_without_overwrite(self):
        run_build(self.manifest)
        original = json.loads(self.state())
        for observed in (None, [], {"a.txt": 3}, {"a.txt": []}, {"../outside": None}, {"a.txt": None, "A.txt": None}):
            with self.subTest(observed=observed):
                state = copy.deepcopy(original)
                state["tasks"]["select"]["observed"] = observed
                path = self.root / ".buildtrace/state.json"
                path.write_text(json.dumps(state), encoding="utf-8")
                before = path.read_bytes()
                with self.assertRaises(BuildError):
                    run_build(self.manifest)
                self.assertEqual(path.read_bytes(), before)

    def test_invalid_candidate_lists_and_input_collisions_are_rejected(self):
        for candidates in ("a.txt", ["a.txt", "A.txt"], ["selector.txt"], ["SELECTOR.txt"],
                           ["a", "a-z", "a/b"], ["tool.py/child"], ["../outside"], [False],
                           [f"file-{i}.txt" for i in range(4097)]):
            with self.subTest(candidates=str(candidates)[:90]):
                self.data["tasks"][0]["discover"] = candidates
                self.save()
                with self.assertRaises(BuildError):
                    load_project(self.manifest)

    def test_candidate_directory_is_not_a_missing_file(self):
        (self.root / "optional.txt").mkdir()
        with self.assertRaisesRegex(BuildError, "not a regular file"):
            run_build(self.manifest)

    def test_candidate_with_file_parent_is_rejected(self):
        (self.root / "parent").write_text("file", encoding="utf-8")
        self.data["tasks"][0]["discover"].append("parent/child.txt")
        self.save()
        with self.assertRaisesRegex(BuildError, "non-directory parent"):
            run_build(self.manifest)


if __name__ == "__main__":
    unittest.main()
