# Readback Matrix

**Status** Approved, 8 December 2026.

**Positioning** Test whether each supported CLI reader can still interpret the exact files produced by each supported writer. The intended user is a maintainer who ships a file format, distributes a CLI, and supports users upgrading on different schedules.

## Opportunity

CausalSpan provides a measured example. Using the same public OTLP fixture and Python environment, revisions `3509288` and `e366b49` both read the earlier writer's counts. Only the newer reader accepted the explicit v1 envelope. A user enabling that output must upgrade downstream readers first. QuorumLens provides a second pilot for versioned histories, where an exit code can distinguish an invalid input from a proven consistency violation. External demand remains untested. [CausalSpan versions](https://github.com/xsparc/causalspan/pull/17) · [QuorumLens history contract](https://github.com/xsparc/quorumlens/pull/4)

Pact exercises HTTP and message contracts. Buf checks Protobuf schema compatibility. Trycmd runs CLI snapshots and is the closest baseline. Readback Matrix would generate the writer-by-reader cases, preserve each writer's actual bytes, evaluate a consumer's domain-specific verdict, and identify the precise pair that broke an upgrade promise. These operations apply equally to Python and Rust executables and can be maintained independently of their file schemas. [Pact](https://docs.pact.io/) · [Buf](https://buf.build/docs/breaking/) · [Trycmd](https://docs.rs/trycmd/latest/trycmd/)

## Workflow

An operator provides two installed CausalSpan revisions and the repository's `tests/fixtures/external-otlp.json`. The legacy writer runs `inspect INPUT --counts-only`. The new writer adds `--counts-version 1`. Both readers run `compare-counts FILE FILE` against both outputs. A successful cell requires exit 0 and all nine expected zero deltas. For this fixed fixture, the legacy reader rejecting the v1 envelope is an explicit expectation, exit 2 with empty stdout.

Proposed command and output for those observed reader results:

```text
$ readback run counts.toml --input tests/fixtures/external-otlp.json
writer output          reader 3509288         reader e366b49
3509288 legacy         accepted, delta zero   accepted, delta zero
e366b49 v1 envelope    expected rejection     accepted, delta zero
4 expectations met, 0 mismatches
```

The new artifact starts with `{"schema_version":1,"interpretation":"observed_counts_only","counts":...}`. Both writers recorded one span, ten input tokens and five output tokens. The four underlying CLI invocations were exercised during this audit. The proposed command is illustrative.

## Architecture

Python 3.11+ with `tomllib`, `subprocess`, `tempfile`, `hashlib`, and `json`. M1 has no runtime package dependencies. A versioned TOML manifest binds operator-selected local commands to writer and reader IDs. The runner invokes argument arrays without a shell. It runs each writer once, hashes its output and passes the same bytes to every reader in an isolated working directory. A small assertion language covers exit code, empty stdout, and exact JSON values at named pointers. The result records version labels, executable and artifact digests, outcomes, and mismatches.

The runner executes trusted programs. A working directory provides file organization only. The caller supplies process isolation when needed. Runtime and dependency identity are separate from the executable hash, particularly for Python entry points.

## Roadmap and validation

| Milestone | Deliverable | Acceptance |
| --- | --- | --- |
| M1 · Working vertical slice | TOML manifest, local runner, four-cell CausalSpan matrix and a text result | All four observations match. Switching the old reader's expectation to acceptance fails exactly one cell and returns a nonzero status. An absent executable is classified separately. |
| M2 · Real-world hardening | Cross-platform process cleanup, bounded output capture, timeouts, and fresh per-cell input copies | Windows and Linux tests cover a hanging child, a noisy writer, malformed JSON, and a reader that rewrites its input. Reordering cells preserves the result. |
| M3 · Ecosystem and interop | QuorumLens history pilot, versioned result JSON, and JUnit output | Use the same runner for Rust and Python. Distinguish a proven failing history from malformed input, retain a report as a CI artifact, and reproduce a failed cell using its saved bytes. |

## Risks and kill criteria

- Version labels and executable hashes can miss interpreter or dependency drift. Require a lockfile digest or immutable environment identifier before comparing environments.
- Golden files can overfit timestamps, paths, and incidental formatting. Check domain observations by default and use exact bytes only for a declared byte-level contract.
- A rejected input can be mistaken for a tool crash. Require a known rejection signature and a valid control fixture for each reader.
- Time-box the pilots to two maintainer-days. Stop if an ordinary pytest or Trycmd suite expresses both matrices, preserves failing bytes, and takes no longer to diagnose a seeded regression. Stop if fewer than two independent consumers need cross-version evidence or neither pilot informs an actual upgrade decision.

M1 was approved for implementation on 8 December 2026. The 9 December 2026
portfolio development request authorizes the next lifecycle-appropriate milestone;
M2 implements the process lifecycle and capture requirements above. Its scoped design
and evidence are in [process execution](process-execution.md).
