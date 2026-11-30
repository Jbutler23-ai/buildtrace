# Plan

Buildtrace should handle tens of thousands of local build steps while explaining which inputs made each result valid.

## Execution and dependencies

- Define how tasks declare inputs and publish complete output sets.
- Keep a simple executor as a reference for clean rebuilds.
- Record dependencies found during execution. Detect cycles introduced by new dependencies.
- Bind each job to its input versions. If a file changes during a job, invalidate the result before it reaches the cache.

## Workers and recovery

- Schedule workers under memory and disk limits, with cancellation and useful failure reports.
- Journal output publication so interruption cannot expose half of a finished output set.
- Recover crashed jobs without discarding outputs that are still valid.
- Keep cache cleanup consistent with active workers and published results.

## Checks

- Generate projects and edit histories locally, then compare incremental output with a clean rebuild.
- Interrupt execution and publication at controlled points. Old complete outputs must remain usable until their replacements are ready.
- Measure graph processing, file hashing, worker memory and temporary disk use separately.

The starter only plans declared graphs. All execution, caching, workers and recovery described here remain to be built. Tests use generated files and tasks, with no remote accounts or production systems.
