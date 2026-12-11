"""Select generated text and report every optional file read or checked."""

import json
import os
from pathlib import Path
import sys

TOOL_REVISION = 1

root, selection, output, depfile = map(Path, sys.argv[1:])
name = selection.read_text(encoding="utf-8").strip()
if name not in {"parts/blue.txt", "parts/green.txt"}:
    raise SystemExit("Unknown selection")
reads = []
missing = []


def read_optional(relative):
    path = root / relative
    if path.is_file():
        reads.append(relative)
        return path.read_text(encoding="utf-8").strip().upper()
    missing.append(relative)
    return None


selected = read_optional(name)
override = read_optional("override.txt")
value = override if override is not None else selected if selected is not None else "MISSING"
text = f"{os.environ['REPORT_PREFIX']} v{TOOL_REVISION}: {value}\n"
output.write_text(text, encoding="utf-8", newline="\n")
depfile.write_text(json.dumps({"reads": reads, "missing": missing}), encoding="utf-8")
