# Buildtrace

Buildtrace runs local build steps and tracks which files they actually use. A step can choose an input while running or check for a file that is missing. Later builds reuse that result only while those observations still match. A failed build leaves the last published build available.

The larger goal is to keep building while edits change the dependency graph. That means discovering new producers, running several workers, cancelling old work, resuming after a crash and explaining why each result was rebuilt or reused. Every published build should match a clean build of its source revision. The current implementation is the serial foundation; that larger engine remains planned.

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
python scripts/discovery_demo.py
python scripts/check_discovery.py
python -m unittest discover -s tests -v
```

The demo works in temporary folders. It checks a first build, unchanged reuse, an edit, agreement with a fresh build, and a failed command that must preserve the previous report. It doesn't edit the repository's example or leave a build cache behind.

The discovery demo chooses between two generated part files and an optional override. It shows an unused file changing without a rebuild, a different selection taking effect, and a missing override appearing. The checker compares incremental builds with fresh runs and separately calculated expected text through seeded edit histories. Neither is a large-project benchmark.

To try the discovery example directly, use `python -m buildtrace run examples/discovery/build.json`. The report is available through `python -m buildtrace output examples/discovery/build.json package report.txt`.

The original graph-only example still works with `python -m buildtrace examples/build.json`. Use `order` explicitly for either a graph or a runnable build manifest.

## What works

- Validated dependencies, stable task order and one build writer per project.
- Commands passed as argument lists, without a shell.
- Declared file inputs and dependency outputs copied into each task's working folder.
- Reported reads and missing-file checks from a declared pool of optional input candidates.
- Cache reuse based on observed candidates, without rerunning for changes to unused candidates.
- Content checks for inputs, command definitions, declared environment, executable bytes and stored outputs.
- Reuse of unchanged results, including downstream reuse when a rebuilt dependency produces the same bytes.
- Complete-build publication through one replaced state file. A failed task, missing output, detected input change or failed publication cannot replace the previous state.
- Status and output commands, per-task timeouts, and `--force` for a fresh execution.

See [the manifest format](docs/format.md) for a complete example and the exact path, environment and output rules.

## Current limits

Task dependencies and candidate paths must be declared before the build. Discovery is limited to file reads and absence checks within that pool, with up to 4,096 candidates per task and a 1 MiB report. Existing candidates are copied when a task runs, even if it later reports using only some of them. There are no dynamically discovered producers, directory-listing observations, parallel workers, revisioned source store, cache eviction, browser interface or automatic crash recovery yet. Old and unpublished output versions stay on disk until manually removed while no build is running.

Commands are trusted local programs, not sandboxed processes. Their declared files are copied, but they can still access the host through absolute paths or their own code. Undeclared files, tool libraries, installed packages and other outside effects are not tracked. Use generated examples and tools with known inputs.

Commands must report every candidate read and absence check that affects their result. Outputs must depend only on tracked file contents, declared settings and known tools. Clocks, randomness, file timestamps, directory listings and undeclared host state do not meet that contract. Buildtrace validates reports and checks that observed copies did not change; it does not intercept reads or prove that a report is complete.

Inputs, the manifest, executables and result files are checked again before publication. This detects changes observed during the build; it does not lock external editors or make the source tree an atomic snapshot. A change after the final check can make a just-published result out of date. `status` and the next build compare it with current inputs.

A hard process kill can leave a writer lock, staging files or unpublished versions. There is no automatic stale-lock removal. Confirm that the build and its commands have stopped before removing `.buildtrace/writer.lock`. Timeouts stop the direct command, not an entire descendant process tree.

The state file is flushed and replaced, but output files and directory entries are not all synchronized for power-loss recovery. This baseline does not claim durability across a power failure. Process-kill recovery and storage limits remain separate work.

The [remaining plan](docs/plan.md) targets 10,000 tasks, 50,000 source files and 100,000 observed edges with four workers, within 2 GiB of total process memory and an 8 GiB build store. These are unmeasured targets. It includes 10,000 replayable worker schedules, crash checks, cache cleanup with active readers and a local graph/history view. The [engine design](docs/engine-design.md) explains how those pieces fit together.

Everything runs offline on the CPU. The examples contain generated data and need no accounts, network services or production systems. Licensed under [MIT](LICENSE).
