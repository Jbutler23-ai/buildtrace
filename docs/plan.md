# Remaining work

The current runner executes declared tasks serially, copies inputs, verifies cached output and publishes a complete build through one state file. It has a small working example and tests for edits, failures and publication boundaries. The work below remains planned.

## Dependencies found during execution

Build steps should be able to report additional files and generated outputs they used. Track those relationships without accepting a result based on missing or outdated inputs. Adding a dependency can change task order or introduce a cycle; both need clear handling.

Check repeated edits against an independent clean-build driver. Include a step that starts or stops reading a file, generated includes, renamed files and a newly introduced cycle. The final output must match the complete source version used by that build.

## Workers and changing inputs

Run several tasks together under shared resource limits. Bind work to source and dependency versions while changes arrive, then discard or restart work whose assumptions no longer hold. Current before-and-after hashes do not solve this coordination problem.

Check deterministic edit schedules while workers pause at known points. Outdated results must not enter the valid cache. Measure execution, hashing and time spent catching up separately.

## Interruption and recovery

Add a recovery record for pending work, defined commit acknowledgement, process-tree cancellation and safe handling of interrupted publication. Reopening after a killed build should identify valid results and unfinished work without manual lock removal.

Terminate processes and inject file-operation failures at named boundaries. A confirmed complete build must remain recoverable under the documented failure model. A failed or interrupted build cannot present part of its output as a completed new build. Power-loss durability needs separate filesystem checks.

## Output lifetime and cache cleanup

Track which workers, published builds and readers still need each version. Apply memory and disk budgets while reclaiming old data. Output ownership also needs to survive task removal and changed declarations.

Check cleanup while readers and workers are paused, then interrupt cleanup itself. Retaining unused files until later is acceptable; removing a required file is not. A cache hit must remain valid after a task changes its dependencies or tool configuration.

## Inspection and scale

Add a local view of the graph, build history and the exact changes behind a rebuild or cache hit. Use it to inspect a failing edit sequence and replay it. Keep the command-line engine usable without the browser.

The proposed scale target is 10,000 tasks and 50,000 generated files within 2 GiB for the engine and its workers. Bound individual files, command output and fanout in the workload definition. This target has not been measured. Start with smaller corpora, report whole-process memory and disk peaks, then set runtime limits from actual results.

These are separate milestones with their own checks, not a promise that a fixed number of hours will finish them. All fixtures are generated locally and run without network services or production systems.
