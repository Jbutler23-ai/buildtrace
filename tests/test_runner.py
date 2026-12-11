import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from buildtrace import BuildError, load_project, output_path, run_build, status
from buildtrace import runner


TOOL = '''from pathlib import Path
import os
import sys
import time
mode, target, *sources = sys.argv[1:]
if mode == "fail":
    Path(target).write_text("partial", encoding="utf-8")
    print("deliberate failure", file=sys.stderr)
    sys.exit(7)
if mode == "sleep":
    time.sleep(10)
if mode == "missing":
    sys.exit(0)
text = "|".join(Path(source).read_text(encoding="utf-8") for source in sources)
if mode == "upper":
    text = text.upper()
elif mode == "lower":
    text = text.lower()
elif mode == "mutate":
    Path(sources[-1]).write_text("changed", encoding="utf-8")
elif mode == "manifest":
    with Path(sources[-1]).open("a", encoding="utf-8") as stream:
        stream.write(" ")
Path(target).write_text(text, encoding="utf-8")
if mode == "extra":
    Path(target).with_name("extra.txt").write_text("undeclared", encoding="utf-8")
'''


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="buildtrace-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.manifest = self.root / "build.json"
        (self.root / "tool.py").write_text(TOOL, encoding="utf-8")
        (self.root / "source.txt").write_text("alpha", encoding="utf-8")
        (self.root / "other.txt").write_text("beta", encoding="utf-8")
        self.data = {"tasks": [
            {"name": "prepare", "inputs": ["tool.py", "source.txt"], "outputs": ["build/upper.txt"],
             "command": ["{python}", "{input:tool.py}", "upper", "{output:build/upper.txt}", "{input:source.txt}"]},
            {"name": "other", "inputs": ["tool.py", "other.txt"], "outputs": ["build/other.txt"],
             "command": ["{python}", "{input:tool.py}", "upper", "{output:build/other.txt}", "{input:other.txt}"]},
            {"name": "package", "needs": ["prepare", "other"], "inputs": ["tool.py"], "outputs": ["dist/report.txt"],
             "command": ["{python}", "{input:tool.py}", "join", "{output:dist/report.txt}", "{dep:prepare:build/upper.txt}", "{dep:other:build/other.txt}"]},
        ]}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps(self.data), encoding="utf-8")

    def output(self):
        return output_path(self.manifest, "package", "dist/report.txt").read_text(encoding="utf-8")

    def state_bytes(self):
        return (self.root / ".buildtrace/state.json").read_bytes()

    def actions(self, report):
        return {item["task"]: item["action"] for item in report["tasks"]}

    def test_first_build_and_noop_reuse(self):
        self.assertFalse(status(self.manifest)["complete"])
        self.assertFalse((self.root / ".buildtrace").exists())
        first = run_build(self.manifest)
        self.assertEqual((first["built"], first["reused"]), (3, 0))
        self.assertEqual(self.output(), "ALPHA|BETA")
        before = self.state_bytes()
        second = run_build(self.manifest)
        self.assertEqual((second["built"], second["reused"]), (0, 3))
        self.assertEqual(self.state_bytes(), before)
        self.assertTrue(status(self.manifest)["complete"])

    def test_edit_only_rebuilds_changed_branch_and_consumer(self):
        run_build(self.manifest)
        (self.root / "source.txt").write_text("gamma", encoding="utf-8")
        pending = {item["task"]: item["ready"] for item in status(self.manifest)["tasks"]}
        self.assertEqual(pending, {"other": True, "prepare": False, "package": False})
        result = run_build(self.manifest)
        self.assertEqual(self.actions(result), {"other": "reused", "prepare": "built", "package": "built"})
        self.assertEqual(self.output(), "GAMMA|BETA")
        forced = run_build(self.manifest, force=True)
        self.assertEqual(forced["built"], 3)
        self.assertEqual(self.output(), "GAMMA|BETA")

    def test_same_content_does_not_rebuild_after_mtime_change(self):
        run_build(self.manifest)
        before = self.state_bytes()
        source = self.root / "source.txt"
        os.utime(source, (source.stat().st_atime + 10, source.stat().st_mtime + 10))
        self.assertEqual(run_build(self.manifest)["built"], 0)
        self.assertEqual(self.state_bytes(), before)

    def test_changed_command_invalidates_result(self):
        run_build(self.manifest)
        self.data["tasks"][0]["command"][2] = "lower"
        self.save()
        result = run_build(self.manifest)
        self.assertEqual(self.actions(result), {"other": "reused", "prepare": "built", "package": "built"})
        self.assertEqual(self.output(), "alpha|BETA")

    def test_declared_environment_is_part_of_identity(self):
        run_build(self.manifest)
        self.data["tasks"][0]["env"] = {"BUILD_VARIANT": "v2"}
        self.save()
        self.assertEqual(self.actions(run_build(self.manifest)), {"other": "reused", "prepare": "built", "package": "reused"})

    def test_deleted_or_tampered_output_is_rebuilt(self):
        for operation in ("delete", "tamper"):
            with self.subTest(operation=operation):
                run_build(self.manifest)
                path = output_path(self.manifest, "prepare", "build/upper.txt")
                if operation == "delete":
                    path.unlink()
                else:
                    path.write_text("wrong", encoding="utf-8")
                with self.assertRaisesRegex(BuildError, "missing or changed"):
                    output_path(self.manifest, "prepare", "build/upper.txt")
                result = run_build(self.manifest)
                self.assertEqual(result["built"], 1)
                self.assertEqual(self.output(), "ALPHA|BETA")

    def test_failed_later_task_keeps_entire_previous_build(self):
        run_build(self.manifest)
        before = self.state_bytes()
        original_path = output_path(self.manifest, "prepare", "build/upper.txt")
        (self.root / "source.txt").write_text("new source", encoding="utf-8")
        self.data["tasks"][2]["command"][2] = "fail"
        self.save()
        with self.assertRaisesRegex(BuildError, "deliberate failure"):
            run_build(self.manifest)
        self.assertEqual(before, self.state_bytes())
        self.assertEqual(output_path(self.manifest, "prepare", "build/upper.txt"), original_path)
        self.assertEqual(self.output(), "ALPHA|BETA")
        self.assertEqual(list((self.root / ".buildtrace/staging").iterdir()), [])
        self.assertFalse((self.root / ".buildtrace/writer.lock").exists())

    def test_first_build_failure_publishes_nothing(self):
        self.data["tasks"][2]["command"][2] = "fail"
        self.save()
        with self.assertRaises(BuildError):
            run_build(self.manifest)
        self.assertFalse((self.root / ".buildtrace/state.json").exists())

    def test_missing_and_extra_outputs_cannot_be_published(self):
        run_build(self.manifest)
        before = self.state_bytes()
        for mode in ("missing", "extra"):
            with self.subTest(mode=mode):
                self.data["tasks"][2]["command"][2] = mode
                self.save()
                with self.assertRaisesRegex(BuildError, "output set differs"):
                    run_build(self.manifest)
                self.assertEqual(self.state_bytes(), before)
                self.assertEqual(self.output(), "ALPHA|BETA")

    def test_publication_failure_keeps_previous_pointer(self):
        run_build(self.manifest)
        before = self.state_bytes()
        (self.root / "source.txt").write_text("next", encoding="utf-8")
        real_replace = os.replace

        def fail_state(source, destination):
            if Path(destination).name == "state.json":
                raise OSError("publication blocked")
            return real_replace(source, destination)

        with patch.object(runner.os, "replace", side_effect=fail_state):
            with self.assertRaisesRegex(OSError, "publication blocked"):
                run_build(self.manifest)
        self.assertEqual(before, self.state_bytes())
        self.assertEqual(self.output(), "ALPHA|BETA")
        self.assertEqual(list((self.root / ".buildtrace").glob("state-*.tmp")), [])

    def test_input_change_during_execution_prevents_publication(self):
        run_build(self.manifest)
        before = self.state_bytes()
        self.data["tasks"][2]["command"] = ["{python}", "{input:tool.py}", "mutate", "{output:dist/report.txt}", str(self.root / "source.txt")]
        self.save()
        with self.assertRaisesRegex(BuildError, "changed during the build"):
            run_build(self.manifest)
        self.assertEqual(before, self.state_bytes())
        self.assertEqual(self.output(), "ALPHA|BETA")

    def test_manifest_change_during_execution_prevents_publication(self):
        run_build(self.manifest)
        before = self.state_bytes()
        self.data["tasks"][2]["command"] = ["{python}", "{input:tool.py}", "manifest", "{output:dist/report.txt}", str(self.manifest)]
        self.save()
        with self.assertRaisesRegex(BuildError, "changed during the build"):
            run_build(self.manifest)
        self.assertEqual(before, self.state_bytes())

    @unittest.skipIf(os.name == "nt", "Executable script fixture uses a POSIX shebang")
    def test_executable_change_during_build_prevents_publication(self):
        run_build(self.manifest)
        before = self.state_bytes()
        tool = self.root / "changing-tool"
        tool.write_text(
            f"#!{sys.executable}\n"
            "from pathlib import Path\nimport sys\n"
            "Path(sys.argv[1]).write_text('generated', encoding='utf-8')\n"
            "p = Path(__file__)\np.write_text(p.read_text() + '\\n# changed\\n')\n",
            encoding="utf-8",
        )
        tool.chmod(0o755)
        self.data["tasks"] = [{"name": "changing", "inputs": [], "outputs": ["changed.txt"],
                               "command": [str(tool), "{output:changed.txt}"]}]
        self.save()
        with self.assertRaisesRegex(BuildError, "build tool.*changed"):
            run_build(self.manifest)
        self.assertEqual(self.state_bytes(), before)

    def test_second_writer_is_rejected(self):
        run_build(self.manifest)
        before = self.state_bytes()
        lock = self.root / ".buildtrace/writer.lock"
        lock.write_text('{"pid": 1}', encoding="utf-8")
        with self.assertRaisesRegex(BuildError, "writer lock"):
            run_build(self.manifest)
        self.assertEqual(self.state_bytes(), before)
        self.assertTrue(lock.exists())

    def test_timeout_preserves_published_build(self):
        run_build(self.manifest)
        before = self.state_bytes()
        self.data["tasks"][2]["command"][2] = "sleep"
        self.save()
        with self.assertRaisesRegex(BuildError, "timeout"):
            run_build(self.manifest, timeout=0.1)
        self.assertEqual(self.state_bytes(), before)

    def test_invalid_timeouts(self):
        for value in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaisesRegex(BuildError, "Timeout"):
                run_build(self.manifest, timeout=value)

    def test_reserved_environment_is_rejected(self):
        for env in ({"HOME": "/other"}, {"tmpdir": "elsewhere"}, {"VAR": "a", "var": "b"}):
            with self.subTest(env=env):
                self.data["tasks"][0]["env"] = env
                self.save()
                with self.assertRaises(BuildError):
                    load_project(self.manifest)

    def test_corrupt_state_is_reported_without_overwrite(self):
        run_build(self.manifest)
        path = self.root / ".buildtrace/state.json"
        path.write_text('{"schema": 999, "tasks": {}}', encoding="utf-8")
        before = path.read_bytes()
        with self.assertRaisesRegex(BuildError, "Invalid stored"):
            run_build(self.manifest)
        self.assertEqual(path.read_bytes(), before)

    def test_removed_task_leaves_no_current_output(self):
        run_build(self.manifest)
        self.data["tasks"] = [self.data["tasks"][0]]
        self.save()
        run_build(self.manifest)
        with self.assertRaisesRegex(BuildError, "No such"):
            output_path(self.manifest, "package", "dist/report.txt")

    def test_invalid_paths_and_duplicate_output_owners(self):
        original = copy.deepcopy(self.data)
        for path in ("../escape", "/absolute", "C:/drive", "a\\b", "a/../b", "a//b", ".", ".buildtrace/state.json"):
            with self.subTest(path=path):
                self.data = copy.deepcopy(original)
                self.data["tasks"][0]["outputs"] = [path]
                self.save()
                with self.assertRaises(BuildError):
                    load_project(self.manifest)
        self.data = copy.deepcopy(original)
        self.data["tasks"][1]["outputs"] = ["build/upper.txt"]
        self.save()
        with self.assertRaisesRegex(BuildError, "conflicts"):
            load_project(self.manifest)

    def test_output_ancestor_conflict(self):
        self.data["tasks"][1]["outputs"] = ["build"]
        self.save()
        with self.assertRaisesRegex(BuildError, "conflicts"):
            load_project(self.manifest)

    def test_undeclared_input_or_dependency_placeholder(self):
        for argument in ("{input:unknown.txt}", "{dep:other:no.txt}", "{dep:prepare:build/upper.txt}", "{unknown}"):
            with self.subTest(argument=argument):
                self.data["tasks"][0]["command"] = ["{python}", argument]
                self.save()
                with self.assertRaises(BuildError):
                    load_project(self.manifest)

    def test_symlink_input_is_rejected(self):
        path = self.root / "source.txt"
        path.unlink()
        try:
            path.symlink_to(self.root / "other.txt")
        except OSError as exc:
            self.skipTest(f"Symlink creation unavailable: {exc}")
        with self.assertRaisesRegex(BuildError, "Links"):
            run_build(self.manifest)

    def test_cli_build_and_read_published_path(self):
        base = [sys.executable, "-B", "-m", "buildtrace"]
        result = subprocess.run(base + ["run", str(self.manifest)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["built"], 3)
        result = subprocess.run(base + ["output", str(self.manifest), "package", "dist/report.txt"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()).read_text(encoding="utf-8"), "ALPHA|BETA")


if __name__ == "__main__":
    unittest.main()
