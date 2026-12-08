"""Prepare the pinned CausalSpan tools and exercise positive and negative matrices."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REVISIONS = {
    "legacy": "3509288de6abdfb92e48c5c8ae3c6a8e7a3eccb0",
    "current": "e366b4962cea40ec3ed650c388fb44821b22d3e2",
}
UPSTREAM = "https://github.com/xsparc/causalspan.git"


def prepare(root: Path, source: str, label: str, revision: str) -> Path:
    checkout = root / label
    if not checkout.exists():
        with TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "source"
            subprocess.run(["git", "init", "--quiet", str(stage)], check=True)
            subprocess.run(
                ["git", "fetch", "--quiet", "--depth=1", source, revision], cwd=stage, check=True
            )
            subprocess.run(
                ["git", "checkout", "--quiet", "--detach", revision], cwd=stage, check=True
            )
            stage.rename(checkout)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout)
    if head != revision or dirty:
        raise RuntimeError(f"unexpected source revision or edits in {label}")
    env = os.environ.copy()
    env.pop("UV_PROJECT_ENVIRONMENT", None)
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(
        ["uv", "sync", "--locked", "--no-dev", "--python", sys.executable],
        cwd=checkout,
        env=env,
        check=True,
    )
    return checkout / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="existing local CausalSpan clone (optional)")
    parser.add_argument("--workspace", type=Path, default=Path(".readback/causalspan"))
    args = parser.parse_args()
    root = args.workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = str(args.source.resolve()) if args.source else UPSTREAM
    bindings = []
    for label, revision in REVISIONS.items():
        interpreter = prepare(root, source, label, revision)
        bindings.extend(["--bind", f"{label}={interpreter}"])
        print(f"{label} revision {revision}", flush=True)
    manifest = HERE / "counts.toml"
    fixture = root / "current/tests/fixtures/external-otlp.json"
    args_list = ["--input", str(fixture), *bindings]
    command = [sys.executable, "-I", "-m", "readback_matrix", "run"]
    subprocess.run([*command, str(manifest), *args_list], check=True)
    with TemporaryDirectory() as temporary:
        negative = Path(temporary) / "negative.toml"
        negative.write_text(
            manifest.read_text("utf-8").replace('legacy = "reject"', 'legacy = "zero"'),
            encoding="utf-8",
        )
        result = subprocess.run(
            [*command, str(negative), *args_list], check=False, text=True, capture_output=True
        )
        print(result.stdout, end="")
        if (
            result.returncode != 1
            or "envelope -> legacy: zero FAIL" not in result.stdout
            or "3 expectations met, 1 mismatch" not in result.stdout
        ):
            raise RuntimeError("negative control did not isolate the expected cell")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
