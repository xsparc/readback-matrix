"""Parse a closed, versioned matrix before executing any program."""

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


class SetupError(ValueError):
    """The matrix could not be prepared or executed."""


@dataclass(frozen=True)
class Command:
    tool: str
    args: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    exit_code: int
    empty: bool
    checks: dict[str, object]


@dataclass(frozen=True)
class Matrix:
    tools: dict[str, str]
    writers: dict[str, Command]
    readers: dict[str, Command]
    verdicts: dict[str, Verdict]
    expectations: dict[tuple[str, str], str]


def table(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise SetupError("expected a TOML table")
    return dict(value)


def named(value: object) -> dict[str, object]:
    rows = table(value)
    if not 1 <= len(rows) <= 64 or any(
        not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,63}", k, re.ASCII) for k in rows
    ):
        raise SetupError("expected 1 to 64 named entries")
    return rows


def commands(value: object, tools: dict[str, str], marker: str) -> dict[str, Command]:
    result = {}
    for name, item in named(value).items():
        spec = table(item)
        tool, args = spec.get("tool"), spec.get("args")
        if set(spec) != {"tool", "args"} or not isinstance(tool, str) or tool not in tools:
            raise SetupError(f"invalid command binding for {name}")
        if not isinstance(args, list) or not all(
            isinstance(a, str) and "\x00" not in a for a in args
        ):
            raise SetupError(f"invalid arguments for {name}")
        if marker not in args or ({"{input}", "{artifact}"} - {marker}).intersection(args):
            raise SetupError(f"{name} requires {marker} as a separate argument")
        result[name] = Command(tool, tuple(args))
    return result


def parse(raw: bytes) -> Matrix:
    try:
        document = tomllib.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise SetupError("invalid UTF-8 TOML manifest") from exc
    if set(document) != {"version", "tools", "writers", "readers", "verdicts", "expect"}:
        raise SetupError("invalid manifest sections")
    if type(document["version"]) is not int or document["version"] != 1:
        raise SetupError("unsupported manifest version")
    tools: dict[str, str] = {}
    for key, executable in named(document["tools"]).items():
        if not isinstance(executable, str) or not executable or "\x00" in executable:
            raise SetupError(f"invalid executable for {key}")
        tools[key] = executable
    writers = commands(document["writers"], tools, "{input}")
    readers = commands(document["readers"], tools, "{artifact}")
    if len(writers) * len(readers) > 256:
        raise SetupError("matrix exceeds 256 cells")
    verdicts = {}
    for name, item in named(document["verdicts"]).items():
        rule = table(item)
        code, empty = rule.get("exit"), rule.get("empty_stdout", False)
        checks = table(rule.get("json", {}))
        try:
            json.dumps(checks, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise SetupError(f"expected JSON-compatible values in {name}") from exc
        if (
            set(rule) - {"exit", "empty_stdout", "json"}
            or type(code) is not int
            or not 0 <= code <= 255
            or type(empty) is not bool
            or (empty and checks)
        ):
            raise SetupError(f"invalid verdict {name}")
        if any((ptr and not ptr.startswith("/")) or re.search(r"~(?![01])", ptr) for ptr in checks):
            raise SetupError(f"invalid JSON pointer in {name}")
        verdicts[name] = Verdict(code, empty, checks)
    cells: dict[tuple[str, str], str] = {}
    expectations = table(document["expect"])
    if expectations.keys() != writers.keys():
        raise SetupError("provide an expectation row per writer")
    for writer, row in expectations.items():
        entries = table(row)
        if entries.keys() != readers.keys():
            raise SetupError(f"incomplete expectation row for {writer}")
        for reader, label in entries.items():
            if not isinstance(label, str) or label not in verdicts:
                raise SetupError(f"unknown verdict for {writer}/{reader}")
            cells[writer, reader] = label
    return Matrix(tools, writers, readers, verdicts, cells)


def read_small(path: Path, limit: int) -> bytes:
    if not path.is_file():
        raise SetupError("expected a regular input file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise SetupError("input exceeds its size limit")
    return data
