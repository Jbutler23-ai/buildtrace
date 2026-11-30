# Buildtrace

A local build engine in Python. The goal is to handle large dependency graphs, reuse valid outputs and recover interrupted work.

This first version only validates a declared task graph and prints a stable order. It rejects missing dependencies, repeated names and cycles. It does not execute commands, read build inputs or cache outputs.

## Run

Use Python 3.11 or later from this folder. There are no runtime dependencies.

```sh
python -m buildtrace examples/build.json
python -m unittest discover -s tests -v
```

The example orders `source`, `geometry`, `textures` and `package`. Names ready at the same time are ordered alphabetically. The JSON describes fictional tasks and contains no commands.

## Next

Add a reference executor and compare incremental results with clean builds. Input fingerprints, discovered dependencies, workers and crash recovery come later. The larger scope is in [the plan](docs/plan.md).
