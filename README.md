# Buildtrace

Buildtrace runs local build steps and reuses their results when the declared inputs still match. It currently runs one task at a time. Each task reads private copies of its inputs and writes a complete set of outputs. A failed build leaves the last published build available.

The longer goal is to handle dependencies discovered during execution, several workers, edits made while a build is running, and recovery after interruption. The difficult part is deciding whether an old result is still valid as those things change.

## Try it

Use Python 3.11 or later from this folder. There are no third-party runtime dependencies.

```sh
python -m buildtrace run examples/project/build.json
python -m buildtrace status examples/project/build.json
python -m buildtrace output examples/project/build.json package report.txt
```

The example builds a catalog, an index, a summary and a combined report from fictional item names. `output` prints the file's path. Run the build again to reuse all four results, then edit `examples/project/items.txt` and build again. Only steps whose inputs or dependency output contents changed need to run.

```sh
python scripts/demo.py
python -m unittest discover -s tests -v
```

The demo works in temporary folders. It checks a first build, unchanged reuse, an edit, agreement with a fresh build, and a failed command that must preserve the previous report. It doesn't edit the repository's example or leave a build cache behind.

The original graph-only example still works with `python -m buildtrace examples/build.json`. Use `order` explicitly for either a graph or a runnable build manifest.

## What works

- Validated dependencies, stable task order and one build writer per project.
- Commands passed as argument lists, without a shell.
- Declared file inputs and dependency outputs copied into each task's working folder.
- Content checks for inputs, command definitions, declared environment, executable bytes and stored outputs.
- Reuse of unchanged results, including downstream reuse when a rebuilt dependency produces the same bytes.
- Complete-build publication through one replaced state file. A failed task, missing output, detected input change or failed publication cannot replace the previous state.
- Status and output commands, per-task timeouts, and `--force` for a fresh execution.

See [the manifest format](docs/format.md) for a complete example and the exact path, environment and output rules.

## Current limits

Dependencies must be declared before the build. There are no workers, discovered dependencies, remote cache, cache eviction, browser interface or automatic crash recovery yet. Old and unpublished output versions stay on disk until manually removed while no build is running.

Commands are trusted local programs, not sandboxed processes. Their declared files are copied, but they can still access the host through absolute paths or their own code. Undeclared files, tool libraries, installed packages and other outside effects are not tracked. Use generated examples and tools with known inputs.

Inputs, the manifest, executables and result files are checked again before publication. This detects changes observed during the build; it does not lock external editors or make the source tree an atomic snapshot. A change after the final check can make a just-published result out of date. `status` and the next build compare it with current inputs.

A hard process kill can leave a writer lock, staging files or unpublished versions. There is no automatic stale-lock removal. Confirm that the build and its commands have stopped before removing `.buildtrace/writer.lock`. Timeouts stop the direct command, not an entire descendant process tree.

The state file is flushed and replaced, but output files and directory entries are not all synchronized for power-loss recovery. This baseline does not claim durability across a power failure. Process-kill recovery and storage limits remain separate work.

The [remaining plan](docs/plan.md) targets larger builds and those missing cases. Its 10,000-step, 50,000-file and 2 GiB figures are unmeasured targets. The current demo is a four-step build, not a scale benchmark.

Everything runs offline on the CPU. The examples contain generated data and need no accounts, network services or production systems. Licensed under [MIT](LICENSE).
