import json
from pathlib import Path

import pytest

from readback_matrix.manifest import SetupError, Verdict, parse, read_small
from readback_matrix.runner import mismatch

MANIFEST = Path(__file__).resolve().parents[1] / "examples/causalspan/counts.toml"


def test_real_manifest_covers_every_cell() -> None:
    matrix = parse(MANIFEST.read_bytes())
    assert len(matrix.expectations) == 4
    assert matrix.expectations["envelope", "legacy"] == "reject"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("version = 1", "version = true"),
        ('legacy = "reject"', 'legacy = "missing"'),
        ('current = "zero"', 'extra = "zero"'),
        ('"{input}"', '"{artifact}"'),
        ('"/delta"', '"bad~2pointer"'),
        ("[writers.legacy]", '[writers."../invalid"]'),
        ("[verdicts.zero.json]", "empty_stdout = true\n[verdicts.zero.json]"),
    ],
)
def test_rejects_invalid_contracts(old: str, new: str) -> None:
    with pytest.raises(SetupError):
        parse(MANIFEST.read_text("utf-8").replace(old, new).encode())


def test_file_and_encoding_limits(tmp_path: Path) -> None:
    path = tmp_path / "manifest"
    path.write_bytes(b"x" * 5)
    with pytest.raises(SetupError):
        read_small(path, 4)
    with pytest.raises(SetupError):
        parse(b"\xff")


def test_json_pointers_and_exact_types() -> None:
    rule = Verdict(0, False, {"/a~1b/0/~0x": True})
    assert mismatch(rule, 0, b'{"a/b":[{"~x":true}]}') is None
    for value in (1, "true", None):
        assert mismatch(rule, 0, json.dumps({"a/b": [{"~x": value}]}).encode()) is not None
    assert mismatch(Verdict(0, False, {"": {"x": True}}), 0, b'{"x":1}') is not None


@pytest.mark.parametrize("blob", [b'{"x":1,"x":1}', b'{"x":NaN}', b"{}", b"bad", b"\xff"])
def test_bad_json_is_a_cell_mismatch(blob: bytes) -> None:
    assert mismatch(Verdict(0, False, {"/x": 1}), 0, blob) is not None


def test_rejection_requires_exit_and_exact_empty_stdout() -> None:
    reject = Verdict(2, True, {})
    assert mismatch(reject, 2, b"") is None
    assert mismatch(reject, 2, b"\n") is not None
    assert mismatch(reject, 0, b"") is not None
