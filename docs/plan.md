# Where Buildtrace is going

Buildtrace is becoming a local build engine for projects whose dependencies change while people edit them. A command can discover another generated file it needs. That file's producer may itself need rebuilding. Meanwhile an edit can make work already running useless. The engine has to repair the graph, decide which results still count and publish one complete build.

Someone should be able to open a result, see which source versions and tools produced it, and replay the changes that led to a wrong rebuild or an unnecessary one. The central check is that a published build matches a clean build of its named source revision.

## Current starting point

The runner executes trusted commands one at a time. It copies inputs, checks output contents and publishes through one state file. Tasks can now report files they read or checked for absence from a declared candidate pool. An unused candidate changing need not rerun a task; a file it read changing, or a missing file appearing, does.

This is bounded file discovery, not a changing task graph. Candidate copies are private working files, not protected from the command itself. The command must report all relevant reads and absence checks. Parallel work, source revisions, recovery and the browser below remain to be built.

## 1. Dependencies that change the build order

Allow a task to request an output from a producer that was not in its original dependency list. Suspend and retry that task when the producer finishes. Record the observed edges for this source revision, remove edges no longer used, and reject a new cycle with the chain that caused it. Cap retries when a command keeps changing its requests.

Use a separate slow executor that rebuilds everything for a frozen input revision. Compare all output bytes after generated histories of source edits, removed files, optional includes and changes in producers. A cyclic or unstable history must fail without replacing the last complete build. Include missing-file probes and directory listings so a new file cannot be silently ignored.

## 2. Editing while four workers build

Give each imported source snapshot a revision. Each job records that revision, its tool settings and the exact versions of its dependencies. Workers can finish in any order, but a result may only publish if it still belongs to the requested revision. Cancel old jobs and keep results that can be proved reusable.

A test scheduler will pause jobs before reading, finishing and publishing. Replay at least 10,000 seeded schedules containing edits, dependency changes and cancellation. Compare against the slow executor, then reduce a failing schedule to the smallest sequence that still fails. Check output contents and publication revision, not just task counts.

## 3. Builds that resume after a crash

Add an append-only execution journal, checkpoints and a recovery pass. Record which command results finished and which complete revision was published. Recover interrupted builds without manually deleting a writer lock. Stop command descendants when cancelling a job.

Kill the build process at each journal and publication boundary. After restart, the visible build must be the old complete revision or the new complete revision. A partial output must never count as finished. Test failed writes and truncated records separately. Define when a save is acknowledged; do not claim power-loss durability until file and directory flushes have been tested under a stated filesystem model.

## 4. Shared results with bounded storage

Keep reusable outputs by content, with references from workers, published builds and readers. Let two local build configurations share identical results without mixing their tool or environment settings. Reclaim unused data while builds and readers are active.

Hold readers open during cleanup and pause workers before they publish. Deleting a required object is a failure. Interrupt cleanup and run recovery before checking every remaining reference. Track cache size, temporary files and logs together so the disk limit covers more than the final outputs.

## 5. A local view of what happened

Build a browser view of source revisions, task dependencies, current workers and output differences. Selecting a rebuilt task should show the changed file, missing-file probe, tool setting or producer that caused it. Selecting an ignored result should show the edit that made it obsolete.

The browser uses the same engine records as the CLI. Test edits, cancellation, restart and history selection through that interface. A visible result must always identify its revision; an old build remains usable while a newer one is running.

## 6. Measure the whole system

The intended corpus has 10,000 tasks, 50,000 source files and up to 100,000 observed dependency edges, with four workers. The target is 2 GiB peak memory for the engine and its worker processes, and an 8 GiB store budget including temporary files and logs. These are targets, not results from the current small examples.

Start with generated 1 KiB text inputs and commands with bounded output. Cover long chains, wide independent branches, shared producers and edits with large fanout. Report hashing time, graph repair, command execution, cancellation catch-up, cache hits, peak memory and peak disk separately. Set runtime limits from measurements on the four-core desktop, and retain the measured workload and hardware with each result.

Run the same corpus at increasing sizes before claiming the full scale. Compare smaller graphs with the independent executor at every change to scheduling or reuse. Large graphs need sampled clean rebuilds plus complete publication and reference checks.

Each part is a substantial milestone with its own result and checks. Buildtrace is intended for sustained work across many sessions. Completing one part does not mean the overall engine is finished. All fixtures are generated locally and run without network services or production systems. See [the engine design](engine-design.md) for the boundaries between source capture, job results and publication.
