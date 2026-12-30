# Roadmap

| Milestone | Deliverable | Acceptance |
| --- | --- | --- |
| M1 · Working vertical slice | TOML manifest, local runner, four-cell CausalSpan matrix and a text result | All four observations match. Switching the old reader's expectation to acceptance fails exactly one cell and returns a nonzero status. An absent executable is classified separately. |
| M2 · Real-world hardening | Cross-platform process cleanup, bounded output capture, timeouts, and fresh per-cell input copies | Windows and Linux tests cover a hanging child, a noisy writer, malformed JSON, and a reader that rewrites its input. Reordering cells preserves the result. |
| M3 · Ecosystem and interop | QuorumLens history pilot, versioned result JSON, and JUnit output | Use the same runner for Rust and Python. Distinguish a proven failing history from malformed input, retain a report as a CI artifact, and reproduce a failed cell using its saved bytes. |

## Risks and kill criteria

M1 is implemented. M2 is implemented for review in the current development branch;
its Windows/Linux regression coverage and execution boundaries are described in
[process execution](docs/process-execution.md). M3 remains the next interoperability milestone.

- Version labels and executable hashes can miss interpreter or dependency drift. Require a lockfile digest or immutable environment identifier before comparing environments.
- Golden files can overfit timestamps, paths, and incidental formatting. Check domain observations by default and use exact bytes only for a declared byte-level contract.
- A rejected input can be mistaken for a tool crash. Require a known rejection signature and a valid control fixture for each reader.
- Time-box the pilots to two maintainer-days. Stop if an ordinary pytest or Trycmd suite expresses both matrices, preserves failing bytes, and takes no longer to diagnose a seeded regression. Stop if fewer than two independent consumers need cross-version evidence or neither pilot informs an actual upgrade decision.

## M3 increment — JUnit integration

Completed runs can emit JUnit tied to retained artifact digests. Versioned JSON now links each observation to the same retained bytes.
The QuorumLens pilot pairs synthetic Python writers with a Rust checker. See examples/quorumlens/pilot.toml and the retained-byte procedure in the README. See `tests/test_run.py`.

M3 replay uses the retained artifact and its recorded digest with a single current reader. See the replay CLI in README and tests/test_run.py.
