import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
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


def test_junit_records_every_cell_and_links_retained_artifact(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    for mismatch in (False, True):
        out = tmp_path / str(mismatch)
        if mismatch:
            manifest.write_text(
                manifest.read_text().replace(
                    hashlib.sha256(source.read_bytes()).hexdigest(), "0" * 64
                )
            )
        result = invoke(
            manifest,
            source,
            "--bind",
            f"py={sys.executable}",
            "--output",
            str(out),
            "--junit",
            "--json-report",
        )
        assert result.returncode == int(mismatch)
        raw = (out / "results.json").read_text()
        assert str(tmp_path) not in raw and "import pathlib" not in raw
        report = json.loads(raw)
        assert report["schema_version"] == 1
        assert report["input_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        assert report["tool_sha256"] == {
            "py": hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
        }
        assert report["mismatches"] == 2 * mismatch
        assert [cell["reader"] for cell in report["cells"]] == ["first", "second"]
        for cell in report["cells"]:
            assert cell["artifact_sha256"] == report["input_sha256"]
            assert cell["exit_code"] == 0
            assert (cell["mismatch"] is not None) == mismatch
        suite = ET.parse(out / "junit.xml").getroot()
        assert suite.get("tests") == "2"
        assert suite.get("failures") == ("2" if mismatch else "0")
        assert [c.get("name") for c in suite] == ["first", "second"]
        for case in suite:
            assert (case.find("failure") is not None) == mismatch
            props = {p.get("name"): p.get("value") for p in case.findall("properties/property")}
            assert props["expected_verdict"] == "digest"
            assert (out / f"{props['artifact_sha256']}.bin").read_bytes() == source.read_bytes()
        assert str(tmp_path) not in (out / "junit.xml").read_text()
    assert counter.read_bytes() == b"xx"


def test_junit_refuses_missing_output_and_incomplete_runs(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    args = ["--bind", f"py={sys.executable}", "--junit"]
    assert invoke(manifest, source, *args).returncode == 2
    assert not counter.exists()
    manifest.write_text(manifest.read_text().replace("import pathlib,sys;", "raise SystemExit(7);"))
    out = tmp_path / "results"
    assert invoke(manifest, source, *args, "--output", str(out)).returncode == 2
    assert not (out / "junit.xml").exists()


def test_reader_overflow_never_publishes_partial_junit(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    original = manifest.read_text()
    manifest.write_text(
        original.replace("import hashlib,json,pathlib,sys;", "print('private-value' * 800000);", 1)
    )
    assert invoke(manifest, source, "--json-report").returncode == 2
    assert not counter.exists()
    args = ["--bind", f"py={sys.executable}", "--junit", "--json-report", "--output"]
    out = tmp_path / "overflow"
    result = invoke(manifest, source, *args, str(out))
    assert result.returncode == 2
    assert "stdout exceeds limit" in result.stderr
    assert "private-value" not in result.stdout + result.stderr
    assert not (out / "junit.xml").exists()
    assert not (out / "results.json").exists()
    manifest.write_text(original)
    next_run = tmp_path / "retry"
    assert invoke(manifest, source, *args, str(next_run)).returncode == 0
    assert ET.parse(next_run / "junit.xml").getroot().get("failures") == "0"
    assert counter.read_bytes() == b"xx"


def test_history_pilot_requires_a_proven_failure_and_rejects_wrong_exit(tmp_path: Path) -> None:
    pilot = Path(__file__).parents[1] / "examples" / "quorumlens"
    matrix = parse((pilot / "pilot.toml").read_bytes())
    assert matrix.readers["rust"].args == ("check", "{artifact}")
    # Substitute a fixture reader so the Python suite requires no external checkout.
    program = """
import json, pathlib, sys
raw = pathlib.Path(sys.argv[1]).read_bytes()
if raw == b"{":
    sys.exit(2)
ops = json.loads(raw)["operations"]
lost = ops[1]["outcome"]["value"] != ops[0]["action"]["value"]
print(json.dumps({"verdict": "fail" if lost else "pass", "linearization": [] if lost else [1, 2]}))
sys.exit(int(lost))
"""
    text = (
        (pilot / "pilot.toml")
        .read_text()
        .replace('["check", "{artifact}"]', json.dumps(["-I", "-c", program, "{artifact}"]))
    )
    manifest = tmp_path / "matrix.toml"
    for broken in (False, True):
        out = tmp_path / str(broken)
        manifest.write_text(
            text.replace('rust = "violation"', 'rust = "invalid"') if broken else text
        )
        result = invoke(
            manifest,
            pilot / "history.json",
            "--bind",
            f"fixture={sys.executable}",
            "--bind",
            f"checker={sys.executable}",
            "--json-report",
            "--output",
            str(out),
        )
        assert result.returncode == int(broken), result.stderr
        report = json.loads((out / "results.json").read_bytes())
        assert report["mismatches"] == int(broken)
        assert [cell["exit_code"] for cell in report["cells"]] == [0, 1, 2]
        for cell in report["cells"]:
            digest = cell["artifact_sha256"]
            assert hashlib.sha256((out / f"{digest}.bin").read_bytes()).hexdigest() == digest


def test_replay_digest_bound_cell_without_writer(tmp_path: Path) -> None:
    source, manifest, counter = fixture(tmp_path)
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()

    def replay(reader: str, expected: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "readback_matrix",
                "replay",
                str(manifest),
                "--writer",
                "bytes",
                "--reader",
                reader,
                "--artifact",
                str(source),
                "--sha256",
                expected,
                "--bind",
                f"py={sys.executable}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    assert replay("first", digest).returncode == 0
    assert source.read_bytes() == original
    assert replay("private-reader", digest).returncode == 2
    source.write_bytes(b"different")
    invalid = replay("second", digest)
    assert invalid.returncode == 2 and "digest mismatch" in invalid.stderr
    assert not invalid.stdout and str(tmp_path) not in invalid.stderr
    result = replay("second", hashlib.sha256(b"different").hexdigest())
    assert result.returncode == 1 and "JSON value differs" in result.stdout
    assert source.read_bytes() == b"different" and not counter.exists()
