import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from readback_matrix.manifest import parse
from readback_matrix.runner import run_matrix


def fixture(root: Path) -> tuple[Path, Path, Path]:
    source = root / "source.bin"
    data = bytes(range(256)) + b"\r\n"
    source.write_bytes(data)
    counter = root / "writer-count"
    writer = (
        "import pathlib,sys; p=pathlib.Path(sys.argv[1]); "
        "p.write_bytes(p.read_bytes()+b'x' if p.exists() else b'x'); "
        "sys.stdout.buffer.write(pathlib.Path(sys.argv[2]).read_bytes())"
    )
    reader = (
        "import hashlib,json,pathlib,sys; p=pathlib.Path(sys.argv[1]); "
        "print(json.dumps({'digest':hashlib.sha256(p.read_bytes()).hexdigest()})); "
        "p.write_bytes(b'mutated')"
    )
    writer_args = json.dumps(["-I", "-c", writer, str(counter), "{input}"])
    reader_args = json.dumps(["-I", "-c", reader, "{artifact}"])
    manifest = root / "matrix.toml"
    manifest.write_text(
        f'''version = 1
[tools]
py = "absent-test-tool"
[writers.bytes]
tool = "py"
args = {writer_args}
[readers.first]
tool = "py"
args = {reader_args}
[readers.second]
tool = "py"
args = {reader_args}
[verdicts.digest]
exit = 0
[verdicts.digest.json]
"/digest" = "{hashlib.sha256(data).hexdigest()}"
[expect.bytes]
first = "digest"
second = "digest"
''',
        encoding="utf-8",
    )
    return source, manifest, counter


def invoke(manifest: Path, source: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "readback_matrix",
            "run",
            str(manifest),
            "--input",
            str(source),
            *args,
        ],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


def test_actual_subprocesses_receive_identical_bytes_once_per_writer(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    original = source.read_bytes()
    output = tmp_path / "retained"
    extra = ["--bind", f"py={sys.executable}", "--output", str(output)]
    result = invoke(manifest, source, *extra)
    assert result.returncode == 0, result.stderr
    assert "2 expectations met, 0 mismatches" in result.stdout
    assert counter.read_bytes() == b"x"
    assert source.read_bytes() == original
    assert (output / (hashlib.sha256(original).hexdigest() + ".bin")).read_bytes() == original
    assert invoke(manifest, source, *extra).returncode == 2
    assert counter.read_bytes() == b"x"


def test_setup_failure_is_distinct_and_starts_no_writer(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    for extra in [[], ["--bind", "typo=no"], ["--bind", "py=a", "--bind", "py=b"]]:
        result = invoke(manifest, source, *extra)
        assert result.returncode == 2
        assert not counter.exists()


def test_mismatch_reports_cell_and_no_child_payload(tmp_path: Path) -> None:
    source, manifest, _ = fixture(tmp_path)
    manifest.write_text(
        manifest.read_text("utf-8").replace('first = "digest"', 'first = "wrong"')
        + "\n[verdicts.wrong]\nexit = 42\n",
        encoding="utf-8",
    )
    result = invoke(manifest, source, "--bind", f"py={sys.executable}")
    assert result.returncode == 1
    assert "bytes -> first: wrong FAIL" in result.stdout
    assert "bytes -> second: digest PASS" in result.stdout
    assert "1 expectation met, 1 mismatch" in result.stdout


def test_child_gets_no_ambient_secret(tmp_path: Path) -> None:
    source, manifest, _ = fixture(tmp_path)
    data = manifest.read_text("utf-8").replace(
        "import hashlib,json,pathlib,sys;",
        "import hashlib,json,pathlib,sys,os; assert 'READBACK_TEST_SECRET' not in os.environ;",
    )
    manifest.write_text(data, encoding="utf-8")
    with patch.dict(os.environ, READBACK_TEST_SECRET="private"):
        assert invoke(manifest, source, "--bind", f"py={sys.executable}").returncode == 0


def test_reordered_mutating_readers_preserve_results(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    matrix = parse(manifest.read_bytes())
    original = source.read_bytes()
    for _ in range(2):
        assert run_matrix(matrix, tmp_path, {"py": sys.executable}, original, None) == 0
        entries = list(matrix.readers.items())[::-1]
        matrix.readers.clear()
        matrix.readers.update(entries)
    assert source.read_bytes() == original
    assert counter.read_bytes() == b"xx"


@pytest.mark.parametrize("payload", ["bad", '{"x":1,"x":1}', '{"x":NaN}'])
def test_malformed_reader_json_is_a_mismatch(tmp_path: Path, payload: str) -> None:
    source, manifest, _ = fixture(tmp_path)
    matrix = parse(manifest.read_bytes())
    from readback_matrix.manifest import Command

    matrix.readers["first"] = Command("py", ("-I", "-c", f"print({payload!r})", "{artifact}"))
    assert run_matrix(matrix, tmp_path, {"py": sys.executable}, source.read_bytes(), None) == 1
