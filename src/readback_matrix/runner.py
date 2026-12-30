"""Run trusted local tools against disposable copies of the same writer output."""

import hashlib
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from .manifest import Command, Matrix, SetupError, Verdict
from .process import capture

LIMIT = 8 * 1024 * 1024


def executable(command: str, base: Path, name: str) -> Path:
    if "/" in command or "\\" in command or Path(command).is_absolute():
        path = (base / command).absolute()
    else:
        located = shutil.which(command)
        if located is None:
            raise SetupError(f"executable unavailable: {name}")
        path = Path(located).absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise SetupError(f"executable unavailable: {name}")
    if os.name == "nt" and path.suffix.lower() != ".exe":
        raise SetupError(f"native executable required: {name}")
    return path


def invoke(
    spec: Command, program: Path, marker: str, data: bytes, working: Path
) -> tuple[int, bytes]:
    working.mkdir()
    artifact = working / "input.bin"
    artifact.write_bytes(data)
    argv = [str(program), *(str(artifact) if arg == marker else arg for arg in spec.args)]
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "LANG") if k in os.environ}
    # Some native runtimes need a writable temp location. Keep it local to this call.
    env.update(TEMP=str(working), TMP=str(working), TMPDIR=str(working))
    try:
        return capture(argv, working, env, limit=LIMIT, timeout=30)
    except OSError as exc:
        raise SetupError(f"could not complete tool: {spec.tool}") from exc
    except SetupError as exc:
        raise SetupError(f"{spec.tool}: {exc}") from exc


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate member")
        result[key] = value
    return result


def reject_constant(value: str) -> object:
    raise ValueError("nonfinite JSON")


def lookup(document: object, pointer: str) -> object:
    for encoded in pointer.split("/")[1:]:
        key = encoded.replace("~1", "/").replace("~0", "~")
        if isinstance(document, dict):
            document = document[key]
        elif isinstance(document, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            document = document[int(key)]
        else:
            raise KeyError(key)
    return document


def mismatch(verdict: Verdict, code: int, output: bytes) -> str | None:
    if code != verdict.exit_code:
        return f"exit {code}, expected {verdict.exit_code}"
    if verdict.empty and output:
        return "expected empty stdout"
    if verdict.checks:
        try:
            document = json.loads(
                output.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant
            )
            for ptr, expected in verdict.checks.items():
                # Canonical JSON distinguishes booleans from numbers even in nested structures.
                if json.dumps(lookup(document, ptr), sort_keys=True) != json.dumps(
                    expected, sort_keys=True
                ):
                    return "JSON value differs"
        except (ValueError, TypeError, KeyError, IndexError, RecursionError):
            return "invalid JSON or missing pointer"
    return None


def run_matrix(
    matrix: Matrix,
    base: Path,
    bindings: dict[str, str],
    source: bytes,
    output: Path | None,
    *,
    junit: bool = False,
    json_report: bool = False,
) -> int:
    if junit and output is None:
        raise SetupError("--junit requires --output")
    if json_report and output is None:
        raise SetupError("--json-report requires --output")
    cells = []
    tools = {}
    suite = ET.Element("testsuite", name="readback", tests=str(len(matrix.expectations)))
    if bindings.keys() - matrix.tools.keys():
        raise SetupError("unknown tool binding")
    programs = {
        k: executable(bindings[k], Path.cwd(), k) if k in bindings else executable(v, base, k)
        for k, v in matrix.tools.items()
    }
    for key, path in programs.items():
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        tools[key] = digest
        print(f"tool {key} sha256={digest}")

    if output is not None:
        output.mkdir(parents=True, exist_ok=False)
    mismatches = 0
    with TemporaryDirectory(prefix="readback-") as tmp:
        root = Path(tmp)
        for i, (writer, producer) in enumerate(matrix.writers.items()):
            code, artifact = invoke(
                producer, programs[producer.tool], "{input}", source, root / f"w{i}"
            )
            if code:
                raise SetupError(f"writer {writer} exited {code}")
            digest = hashlib.sha256(artifact).hexdigest()
            print(f"artifact {writer} sha256={digest}")
            if output is not None:
                # Use content addresses, independent of labels and host filename conventions.
                retained = output / f"{digest}.bin"
                if not retained.exists():
                    retained.write_bytes(artifact)
            for j, (reader, consumer) in enumerate(matrix.readers.items()):
                code, observed = invoke(
                    consumer, programs[consumer.tool], "{artifact}", artifact, root / f"r{i}-{j}"
                )
                label = matrix.expectations[writer, reader]
                reason = mismatch(matrix.verdicts[label], code, observed)
                mismatches += int(reason is not None)
                if json_report:
                    cells.append(
                        {
                            "writer": writer,
                            "reader": reader,
                            "artifact_sha256": digest,
                            "expected_verdict": label,
                            "exit_code": code,
                            "mismatch": reason,
                        }
                    )
                if junit:
                    case = ET.SubElement(suite, "testcase", classname=writer, name=reader)
                    properties = ET.SubElement(case, "properties")
                    ET.SubElement(properties, "property", name="artifact_sha256", value=digest)
                    ET.SubElement(properties, "property", name="expected_verdict", value=label)
                    if reason is not None:
                        ET.SubElement(case, "failure", type="mismatch", message=reason)
                print(
                    f"{writer} -> {reader}: {label} " + (f"FAIL ({reason})" if reason else "PASS")
                )
    if junit and output is not None:
        suite.set("failures", str(mismatches))
        with (output / "junit.xml").open("xb") as stream:
            ET.ElementTree(suite).write(stream, encoding="utf-8", xml_declaration=True)
    if json_report and output is not None:
        report = {
            "schema_version": 1,
            "input_sha256": hashlib.sha256(source).hexdigest(),
            "tool_sha256": tools,
            "cells": cells,
            "mismatches": mismatches,
        }
        with (output / "results.json").open("x", encoding="utf-8", newline="\n") as file:
            json.dump(report, file, sort_keys=True, indent=2)
            file.write("\n")
    passed = len(matrix.expectations) - mismatches
    expectations = "expectation" if passed == 1 else "expectations"
    failures = "mismatch" if mismatches == 1 else "mismatches"
    print(f"{passed} {expectations} met, {mismatches} {failures}")
    return int(bool(mismatches))


def replay_cell(
    matrix: Matrix,
    base: Path,
    bindings: dict[str, str],
    writer: str,
    reader: str,
    artifact: bytes,
    digest: str,
) -> int:
    """Evaluate the current expectation on a private copy without running the writer."""
    if (writer, reader) not in matrix.expectations:
        raise SetupError("unknown writer or reader")
    if hashlib.sha256(artifact).hexdigest() != digest:
        raise SetupError("retained artifact digest mismatch")
    consumer = matrix.readers[reader]
    tool = consumer.tool
    if bindings.keys() - {tool}:
        raise SetupError("only bind the selected reader tool")
    program = (
        executable(bindings[tool], Path.cwd(), tool)
        if tool in bindings
        else executable(matrix.tools[tool], base, tool)
    )
    with program.open("rb") as stream:
        print(f"tool {tool} sha256={hashlib.file_digest(stream, 'sha256').hexdigest()}")
    with TemporaryDirectory(prefix="readback-") as tmp:
        code, observed = invoke(consumer, program, "{artifact}", artifact, Path(tmp) / "reader")
    label = matrix.expectations[writer, reader]
    reason = mismatch(matrix.verdicts[label], code, observed)
    print(f"artifact {writer} sha256={digest}")
    print(f"{writer} -> {reader}: {label} " + (f"FAIL ({reason})" if reason else "PASS"))
    return int(reason is not None)
