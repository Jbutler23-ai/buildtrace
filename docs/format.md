# Build manifests

A manifest is JSON with one `tasks` list. Paths are relative to the manifest's directory.

```json
{
  "tasks": [
    {
      "name": "catalog",
      "inputs": ["step.py", "items.txt"],
      "outputs": ["catalog.json"],
      "command": ["{python}", "{input:step.py}", "catalog", "{input:items.txt}", "{output:catalog.json}"]
    },
    {
      "name": "summary",
      "needs": ["catalog"],
      "inputs": ["step.py"],
      "outputs": ["summary.txt"],
      "command": ["{python}", "{input:step.py}", "summary", "{dep:catalog:catalog.json}", "{output:summary.txt}"]
    }
  ]
}
```

Task names start with a letter, digit or underscore. The remaining characters may also include dots and dashes. Names must be unique, including case differences. `needs` and `inputs` default to empty lists. `outputs` must name at least one file. Unknown fields and command placeholders are errors.

The graph must have no cycles, missing dependencies or repeated dependency names. Ready tasks run in alphabetical order. The runner is serial.

## Files and commands

Use forward slashes in paths. Absolute paths, drive prefixes, `..`, repeated slashes, links, junctions and paths inside `.buildtrace` are not allowed in input and output declarations. Declared outputs cannot overlap or share an owner, even through case differences or ancestor paths such as `result` and `result/part.txt`.

Outputs are logical names inside Buildtrace's store. They are not written over source files in the project directory. Use the `output` command to find the last published version. Those files should be treated as read-only; modification or deletion invalidates their cached result.

The `command` field is an argv list. Buildtrace does not invoke a shell. These placeholders must occupy a whole argument:

| Argument | Meaning |
| --- | --- |
| `{python}` | The Python interpreter running Buildtrace |
| `{input:path}` | A private copy of a declared input |
| `{inputs}` | The task-local directory holding declared inputs and present discovery candidates |
| `{depfile}` | Where a task with discovery candidates must write its JSON dependency report |
| `{dep:task:path}` | A copy of a declared dependency's output |
| `{output:path}` | The staged destination for a declared output |

The executable can be `{python}`, an absolute executable path or a name found on `PATH`. Scripts used as arguments must be declared as inputs. Every output's parent directory is created before the command runs. The command must create every declared output and no extra file inside the output directory. A missing output, unexpected file or output link fails the build.

The command runs in its own staging directory. Standard input is closed. Standard output and error go to temporary log files; on failure, the last 4 KiB of stderr, or stdout when stderr is empty, is included in the error. Successful logs are not retained. Large logs and outputs currently have no disk quota.

The default timeout is 60 seconds per command. `--timeout SECONDS` changes it. Exit codes are `0` for a completed CLI operation, `2` for invalid input or a failed build, and `130` for a keyboard interruption. A `status` command that reports `complete: false` still exits `0`; inspect its JSON result.

## Choosing input files during execution

An optional `discover` list names up to 4,096 candidate file paths. Unlike `inputs`, these files may be absent. Candidates and declared inputs must not overlap, differ only by case or contain one another. Directories and links are not valid candidate files.

When a task runs, Buildtrace copies every present candidate into `{inputs}`. The task reads those copies and writes a report at `{depfile}` before exiting successfully. The report has exactly two lists, for example:

```json
{"reads": ["parts/blue.txt"], "missing": ["override.txt"]}
```

Report paths are relative to the project, using the exact spelling in `discover`. The lists cover only candidates; ordinary declared inputs are already tracked. A path must not appear twice or in both lists. The report must agree with the copied snapshot, contain no unknown paths or fields, and fit within 1 MiB. A missing, malformed or inconsistent report fails the build. An empty pair of lists is allowed when the result does not depend on any candidate.

The fingerprint includes the candidate list and the observed contents or absence. Subsequent cache checks inspect only the previously reported candidates, along with declared inputs, task definitions, dependencies, tools and environment. An unused candidate changing does not itself invalidate a result. Changing the candidate list does. If a declared selector switches to another candidate, the task runs again and replaces its old observations with its new ones.

Before publication, the runner checks observed source files and absences again, including those from reused results. It also checks that declared inputs, observed candidate copies and copied dependency outputs were not changed by a command. A report is a contract with a trusted program, not automatic filesystem tracing. Programs must report every relevant observation and must not depend on untracked timestamps, directory listings, randomness or host state. See `examples/discovery` for a working two-step build.

## Environment

Commands receive `PATH`, fixed locale/timezone and Python settings, plus the Windows system variables needed to launch tools where present. Other host environment variables are not inherited. Optional `env` entries are string values and become part of the task fingerprint.

Buildtrace supplies task-local temporary and home folders through `TMP`, `TEMP`, `TMPDIR` and `HOME`. Those four values are reserved and should not be declared in `env`. Commands should not depend on their particular staging path. Executable contents are hashed, but their imported libraries and operating-system dependencies are not automatically tracked.

## Publication and reuse

For each task, Buildtrace hashes the command, declared environment, executable, file contents, discovery observations, output names and dependency output checksums. A stored result is reusable only when that fingerprint matches and every stored output still has its recorded contents. File modification times do not determine reuse.

Each newly built output set is moved into a new version directory. Nothing becomes the current build until all tasks succeed. The runner then checks source contents, the manifest, executable identities and result files again. One atomic state-file replacement selects all current task versions together. A command failure or failed replacement leaves the previous state file unchanged. New versions from a failed attempt may remain as unused files.

`status` evaluates the current manifest and files without running commands. If a dependency needs rebuilding, its consumers are reported as pending too, even when the dependency might later reproduce the same bytes. `output` reads the last published build, which may be older than the current manifest or source tree. These operations serve different purposes.

`--force` runs every task with the same input-copy and publication rules. Comparing its results with incremental builds is useful, but it is not an independent implementation of the executor. The demo also checks the final text against an explicit expected answer.

Each project root needs its own `.buildtrace` cache for its state file, writer lock, output versions and staging files. The cache is generated build data and is covered by `.gitignore`. Remove it only after all builds and readers have stopped and you no longer need its stored results.

State schema 2 stores each result's observed paths with a SHA-256 digest for a read or `null` for an absence check. Schema 1 remains readable for access to old published output. Its results rebuild once before being reused under the new fingerprint format. Malformed stored state is rejected rather than silently discarded.
