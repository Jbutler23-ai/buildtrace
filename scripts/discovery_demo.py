"""Show selected inputs, unused edits and a missing override becoming present."""

import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buildtrace import output_path, run_build


def main():
    source = Path(__file__).resolve().parents[1] / "examples/discovery"
    results = []
    with tempfile.TemporaryDirectory(prefix="buildtrace-discovery-demo-") as temporary:
        project = Path(temporary) / "project"
        shutil.copytree(source, project, ignore=shutil.ignore_patterns(".buildtrace", "__pycache__"))
        manifest = project / "build.json"

        def check(label, built, expected):
            result = run_build(manifest)
            actual = output_path(manifest, "package", "report.txt").read_text(encoding="utf-8")
            assert actual == "Generated catalog\n" + expected + "\n", (label, actual)
            assert result["built"] == built, (label, result)
            results.append({"change": label, "built": result["built"], "reused": result["reused"], "result": expected})

        check("first build", 2, "Parts v1: PANEL")
        check("no changes", 0, "Parts v1: PANEL")
        (project / "parts/green.txt").write_text("shelf\n", encoding="utf-8")
        check("unselected part edited", 0, "Parts v1: PANEL")
        (project / "selection.txt").write_text("parts/green.txt\n", encoding="utf-8")
        check("selection changed", 2, "Parts v1: SHELF")
        (project / "override.txt").write_text("cabinet\n", encoding="utf-8")
        check("missing override appeared", 2, "Parts v1: CABINET")
        (project / "parts/green.txt").write_text("rail\n", encoding="utf-8")
        check("selected input edited but override still wins", 1, "Parts v1: CABINET")
        (project / "override.txt").unlink()
        check("override removed", 2, "Parts v1: RAIL")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
