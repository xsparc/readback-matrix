# Readback Matrix

Test whether installed CLI versions can still read each other's files. The first milestone covers the two CausalSpan revisions in the [design](docs/RFC.md). See the [roadmap](ROADMAP.md) for acceptance criteria.

## Development

Use Python 3.11 or newer and uv. From the repository root:

```sh
uv sync --locked
uv run readback --version
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
uv run python scripts/check_governance.py --strict
uv build
```

Apache-2.0. See [LICENSE](LICENSE).
