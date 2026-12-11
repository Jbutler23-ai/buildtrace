"""Check a real build, reuse, edits, failure and a fresh build in temporary folders."""

import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buildtrace import BuildError, output_path, run_build


def main():
    source = Path(__file__).resolve().parents[1] / "examples/project"
    with tempfile.TemporaryDirectory(prefix="buildtrace-demo-") as temporary:
        root = Path(temporary)
        project = root / "incremental"
        shutil.copytree(source, project, ignore=shutil.ignore_patterns(".buildtrace", "__pycache__"))
        manifest = project / "build.json"
        first = run_build(manifest)
        expected = "Items: 3\n1. beam\n2. bracket\n3. panel\n"
        actual = output_path(manifest, "package", "report.txt").read_text(encoding="utf-8")
        assert actual == expected, (actual, expected)
        repeat = run_build(manifest)
        assert repeat["built"] == 0 and repeat["reused"] == 4
        (project / "items.txt").write_text("beam\npanel\nbracket\nrail\n", encoding="utf-8")
        changed = run_build(manifest)
        expected = "Items: 4\n1. beam\n2. bracket\n3. panel\n4. rail\n"
        published = output_path(manifest, "package", "report.txt").read_bytes()
        assert published.decode("utf-8") == expected
        fresh = root / "fresh"
        shutil.copytree(project, fresh, ignore=shutil.ignore_patterns(".buildtrace", "__pycache__"))
        run_build(fresh / "build.json")
        assert output_path(fresh / "build.json", "package", "report.txt").read_bytes() == published
        original_manifest = manifest.read_bytes()
        data = json.loads(original_manifest)
        data["tasks"][-1]["command"] = ["{python}", "-c", "raise SystemExit(9)"]
        manifest.write_text(json.dumps(data), encoding="utf-8")
        try:
            run_build(manifest)
        except BuildError:
            pass
        else:
            raise AssertionError("Failed command was accepted")
        assert output_path(manifest, "package", "report.txt").read_bytes() == published
        manifest.write_bytes(original_manifest)
        assert run_build(manifest)["built"] == 0
        print(json.dumps({"first_built": first["built"], "repeat_reused": repeat["reused"], "edit_built": changed["built"], "fresh_matches": True, "failed_build_preserves_previous": True}, indent=2))


if __name__ == "__main__":
    main()
