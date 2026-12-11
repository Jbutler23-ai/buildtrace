# Revisions, discovery and publication

This describes the larger engine. Unless called out as current behavior, it is a design to implement and test.

## One source revision, one published build

A source revision records file contents, absent paths, directory entries, the build definition and tool settings. A job reads an immutable view of that revision. Its result records the observations used to produce each output. A complete-build record chooses a consistent set of results and becomes visible through one publication pointer.

Edits made through the future engine create a new revision. External editors cannot be treated as an atomic filesystem snapshot. Importing outside changes needs an explicit capture protocol that retries on detected changes; this limitation must remain visible. Revisions only describe the input version actually captured, not a promise that the host filesystem stopped changing.

The current runner has private input copies and final checks. It has no revisioned source store, and an outside change after the final check may make the result outdated. Do not describe the current state file as solving live edit coordination.

## Observations are more than successful reads

Reading `theme.txt`, checking that `override.txt` is absent, and listing `assets/` can all affect a command. Reuse must account for every kind of observation supported by the task protocol. Tool configuration and environment also belong to the result's identity.

The current discovery protocol handles reads and absence checks inside a finite declared candidate pool. It does not intercept system calls, discover arbitrary host files, observe directory listings or prove that a command reported everything. Commands are trusted and must follow the protocol. A real compiler adapter would need to describe its library and include-search behavior too.

The next graph protocol adds requests for generated outputs. A job that discovers an unavailable producer output returns a dependency request rather than a publishable result. The coordinator inserts that edge, checks for cycles, runs the producer and retries against a defined revision. A bounded retry count prevents an unstable command from running forever.

## A result arriving late

A job carries a source revision, command identity, observed dependencies and an attempt ID. The coordinator checks those before admitting the result to the requested build. Finishing successfully is not enough. A result from an obsolete attempt may become reusable evidence for its original inputs, but cannot be labelled as the current revision.

Worker messages and journal records need idempotent handling. Repeated completion messages must not create two publications. Cancellation has to cover a command's descendants and release its resource reservations without losing objects still held by a reader.

## Storage ownership

Content objects are immutable. The journal and complete-build records refer to them by identity. Reader leases, active jobs and retained build versions keep objects live. Cleanup first computes a retained set, then removes only unreferenced objects. A new publication cannot race with cleanup and point to an object it just deleted.

Local configurations may share content objects, but their command and environment identities remain separate. Identical bytes are shareable; a result with different assumptions is not automatically a cache hit.

## Evidence for correctness

The production scheduler and cache cannot be their own only oracle. A slow test driver will execute small frozen graphs without reuse. Tiny generated commands also have directly computed expected outputs. Compare both with incremental results after edits, missing-file transitions and changes in the graph.

For concurrency, generate and replay schedules rather than relying on sleeps. Save failing seeds and reduce their event sequences. For recovery, crash at journal and publication boundaries, then validate all referenced files and the selected complete revision. The checks must remain runnable without the browser.

The current discovery checker compares incremental and fresh runs and separately computes expected content for its small generated pipeline. That provides evidence for that pipeline, not a proof for arbitrary commands, parallel scheduling or crash recovery.
