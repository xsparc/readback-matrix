# Readback Matrix

Find out which installed CLI versions can read the files each writer produces. A versioned TOML manifest defines commands and expected outcomes. Readback runs each writer once, gives every reader its own copy of the same bytes, and reports the exact pair behind a mismatch. The runner uses the Python standard library.

## Try the CausalSpan matrix

From this checkout, with Git, uv and Python 3.11 or newer installed:

```sh
uv sync --locked
uv run python examples/causalspan/pilot.py
```

The first run fetches two pinned CausalSpan commits and installs each checkout with its own dependency lock under `.readback/causalspan/`. Subsequent runs reuse them. If you already have the commits, pass `--source PATH_TO_CAUSALSPAN_CLONE`. The pilot loads the upstream OTLP fixture, records the executable and artifact SHA-256 values, and checks these four observations:

```text
legacy -> legacy: zero PASS
legacy -> current: zero PASS
envelope -> legacy: reject PASS
envelope -> current: zero PASS
4 expectations met, 0 mismatches
```

The pilot then changes only the old reader’s expectation for the envelope. The engine returns 1 and identifies that pair. The pilot itself returns 0 when both controls behave as expected. The complete manifest includes all nine expected zero deltas. [CausalSpan matrix](examples/causalspan/counts.toml)

## Run your own matrix

```sh
readback run matrix.toml --input fixture.bin --bind older=./bin/older --bind newer=./bin/newer --output retained
```

Run the installed command directly or prefix it with `uv run`. Use the installed native executable paths for your platform. `--output` is optional and must name a new directory. Its files are named by SHA-256. The lines beginning with `artifact` map writer IDs to their files. On interruption or setup failure, it can contain earlier completed writers.

| Manifest section | Meaning |
| --- | --- |
| `version = 1` and `[tools]` | Bind each tool ID to an executable on PATH or a relative path from the manifest. A command-line binding resolves relative to the caller’s directory. |
| `[writers.ID]` | Specify `tool` and an `args` array. Use `{input}` as a whole argument. Stdout becomes the artifact. |
| `[readers.ID]` | Specify `tool` and `args` with at least one `{artifact}` argument. A reader can use it more than once. |
| `[verdicts.ID]` | Require an integer `exit` code. Optionally require `empty_stdout = true` or use a `json` table of JSON Pointer keys and exact JSON values. An empty pointer selects the entire document. |
| `[expect.WRITER]` | Assign a named verdict to each reader. Every pair needs an explicit expectation. |

Exit 0 means every expectation matched. Exit 1 means one or more reader observations differed. Exit 2 means setup or execution failed, including a missing tool, a failed writer, or a timeout. A reader’s expected nonzero exit can pass its cell.

## Boundaries

Manifests execute trusted local tools. Child commands run without a shell, with a small environment allowlist and a fresh working directory per call. The runner admits 64 KiB manifests, up to 256 pairs, and inputs and captured stdout up to 8 MiB. Stdout is captured in bounded memory; one excess byte fails execution immediately. Each invocation gets 30 seconds. Output overflow and timeout are setup failures, never expected reader rejections.

On Windows, a gated launcher joins a kill-on-close job before starting the tool. On Linux and other POSIX systems, each tool starts a new session. The runner terminates the owned job or process group after success, failure, timeout, or interruption. Windows job assignment must succeed or the tool never starts. Tools that deliberately escape a POSIX process group are outside this cleanup contract. These controls do not restrict files a trusted tool writes itself or turn the runner into a sandbox.

Executable digests identify the selected files. The example also prints the upstream revisions because two Python environments can share identical interpreter bytes. [M2 design and verification](docs/process-execution.md)

## Development

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run python scripts/check_governance.py --strict
uv build
```

[Design](docs/RFC.md) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md) · [Apache-2.0 license](LICENSE)

## Collect JUnit results for a CI matrix

Add `--output results --junit` to a normal `readback run` invocation.
After all cells complete, `results/junit.xml` contains one testcase per
writer/reader pair. Its properties record the expected verdict and the
SHA-256 identifying the adjacent retained `.bin` file. A correctly expected
reader rejection passes. A mismatch produces a failure and exit 1.
Setup failures return 2 and do not produce a completed suite. Always use a
new directory. The XML excludes command paths and captured streams, but
the retained bytes can be sensitive. Upload only the XML if appropriate.

## Compare results in automation

Add `--json-report --output run-1` to a matrix run. After all cells finish,
`run-1/results.json` records schema_version 1, the input SHA-256, executable
digests by tool ID, a mismatch count and one cell per writer and reader.
Each cell records both IDs, the expected verdict, observed exit code and
artifact SHA-256. A null mismatch means the expectation held, including
expected rejection. Open `<artifact_sha256>.bin` to inspect the exact input.
The report excludes paths and child output. Treat labels, hashes and retained
bytes as private. Combine with `--junit` if needed. Discard the directory on
exit 2. Exit 1 still produces a complete report.

## Check QuorumLens histories

With a trusted Python 3 interpreter and QuorumLens binary on PATH, run
`readback run examples/quorumlens/pilot.toml --input examples/quorumlens/history.json --output history-run --json-report --junit`.
Use --bind fixture=PATH and --bind checker=PATH for explicit executables.

The Python writers preserve a valid history, change a completed read to
lose a write, or truncate the JSON. The Rust reader must respectively
produce a passing order, prove a violation or reject malformed bytes with
empty stdout. Exit 2 alone could also indicate an exhausted search budget.
Reproduce a cell with quorumlens check on its retained SHA-256 .bin file.
Change the lost row to invalid in a copy to trigger exactly one mismatch.

## Reproduce a single cell

Copy the writer, reader and artifact SHA-256 from a trusted results.json.
Run `readback replay MATRIX.toml --writer WRITER --reader READER --artifact RUN/DIGEST.bin --sha256 DIGEST`.
Bind only the selected reader tool if needed. The digest is checked before
launch. The reader receives a disposable copy, and the writer never runs.
Exit 0 means the current expectation held, 1 means mismatch and 2 means
setup failure. Compare the printed executable digest with the old report.
The manifest, bindings and dependencies still need independent review.
