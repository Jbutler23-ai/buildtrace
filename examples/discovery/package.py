"""Wrap the chosen text in a small report."""

from pathlib import Path
import sys

source, output = map(Path, sys.argv[1:])
output.write_bytes(b"Generated catalog\n" + source.read_bytes())
