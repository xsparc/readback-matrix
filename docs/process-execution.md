# M2: bounded command execution

Baseline: `a9b26159f25fcad6f980cacf2b28d0835ac2e002`. Reviewed 9 December 2026.
The healthy M1 runner already preserved writer bytes between cells. Its file capture
checked size after completion, however, and `subprocess.run(timeout=30)` killed only
the direct child. A noisy command could exhaust storage and a reader could keep
running after its cell finished. Fixing these promised M2 behaviors takes priority
over adding M3 output formats to an unreliable execution lifecycle.

## Execution contract

`process.capture` reads stdout in 4 KiB chunks into a buffer capped at 8 MiB. One
additional byte triggers termination and a setup error. There is no intermediate
stdout file. Stderr is discarded and stdin is closed to the tool. The fixed 30-second
deadline covers launch and execution. Retained writer artifacts are still created
only after successful bounded execution.

POSIX uses a new session and kills the process group in `finally`, including after
a normal exit. Windows uses a job with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, without
breakaway permission. A small Python launcher waits for a one-byte gate; the parent
assigns its job before releasing it. Thus no tool can spawn between process creation
and job assignment. If assignment fails, execution fails before the tool starts.
The launcher forwards the tool's exit status and uses a separate, private control
pipe to distinguish failure to start from an ordinary reader exit.

The output reader runs on a dedicated thread because Windows anonymous pipes cannot
be selected like POSIX descriptors. Cleanup terminates the process tree before
joining that reader and closes the streams. Reader payloads and private paths are
excluded from errors. The runner remains for trusted binaries: this is neither a
filesystem quota nor isolation from deliberately escaped POSIX sessions.

## Verification

The full suite covers exact output bounds, overflow on immediate exit and while
hanging, exit-code preservation, launch failure, timeout, descendant termination
on all three completion paths, refusal before a failed Windows job assignment,
malformed JSON, input mutation, and reader-order invariance. PID liveness checks
provide an independent cleanup observation. Existing executable and artifact digest
checks and the CausalSpan positive/negative pilot remain in CI.

Local verification on Windows with Python 3.12:

```sh
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
uv run --no-sync mypy --platform linux
uv run --no-sync pytest -q
uv run --no-sync python scripts/check_governance.py --strict
uv build --offline --no-python-downloads
uv run --no-sync python examples/causalspan/pilot.py
```

The hosted workflow runs the same checks and real pilot on Windows/Linux with
Python 3.11 and 3.14. This document records the implementation's verification scope;
the draft PR links the observed job results. No changes to the manifest schema,
runtime dependency policy, expected-reader rejection semantics, or public version.

## Direction evidence

Microsoft documents both descendant membership and termination on closing the last
job handle in [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).
Python documents `start_new_session` and direct-child timeout handling in
[subprocess](https://docs.python.org/3/library/subprocess.html).
These sources were checked on 9 December 2026; they support the lifecycle design,
not claims of security isolation or testing on every operating system.

## JUnit and retries

An oversized reader response interrupts the run with exit 2. Even if the
writer completed, no JUnit suite is published for the incomplete matrix.
A retained artifact can already exist. Supply a fresh output directory for
a retry and consume only the report from a completed run.
