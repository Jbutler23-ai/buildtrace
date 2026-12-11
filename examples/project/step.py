"""Small generated-data build steps used by the example and demo."""

import json
from pathlib import Path
import sys


mode, source_name, output_name, *extra = sys.argv[1:]
source = Path(source_name)
output = Path(output_name)
if mode == "catalog":
    names = sorted({line.strip() for line in source.read_text(encoding="utf-8").splitlines() if line.strip()})
    text = json.dumps({"items": names}, sort_keys=True) + "\n"
elif mode == "summary":
    names = json.loads(source.read_text(encoding="utf-8"))["items"]
    text = f"Items: {len(names)}\n"
elif mode == "index":
    names = json.loads(source.read_text(encoding="utf-8"))["items"]
    text = "\n".join(f"{position + 1}. {name}" for position, name in enumerate(names)) + "\n"
elif mode == "package":
    text = source.read_text(encoding="utf-8") + Path(extra[0]).read_text(encoding="utf-8")
else:
    raise SystemExit(f"Unknown mode: {mode}")
output.write_text(text, encoding="utf-8", newline="\n")
