"""Check compatibility across installed writers and readers."""

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from .manifest import SetupError, parse, read_small
from .runner import LIMIT, replay_cell, run_matrix


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="readback", description=__doc__)
    parser.add_argument("--version", action="version", version=version("readback-matrix"))
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="execute a trusted local compatibility matrix")
    run.add_argument("manifest", type=Path)
    run.add_argument("--input", required=True, type=Path, help="input fixture for every writer")
    replay = commands.add_parser("replay", help="recheck retained bytes with one trusted reader")
    replay.add_argument("manifest", type=Path)
    replay.add_argument("--writer", required=True)
    replay.add_argument("--reader", required=True)
    replay.add_argument("--artifact", required=True, type=Path)
    replay.add_argument("--sha256", required=True)
    for command in (run, replay):
        command.add_argument(
            "--bind",
            action="append",
            default=[],
            metavar="ID=EXECUTABLE",
            help="override a tool with an installed executable",
        )
    run.add_argument("--output", type=Path, help="retain writer bytes in a new directory")
    run.add_argument(
        "--junit",
        action="store_true",
        help="write junit.xml beside retained writer bytes (requires --output)",
    )
    run.add_argument(
        "--json-report",
        action="store_true",
        help="write versioned results.json beside retained artifacts (requires --output)",
    )
    args = parser.parse_args(argv)
    try:
        matrix = parse(read_small(args.manifest, 65536))
        bindings: dict[str, str] = {}
        for binding in args.bind:
            name, sep, value = binding.partition("=")
            if not sep or not value or name in bindings:
                raise SetupError("expected a unique binding ID=EXECUTABLE")
            bindings[name] = value
        if args.command == "replay":
            return replay_cell(
                matrix,
                args.manifest.absolute().parent,
                bindings,
                args.writer,
                args.reader,
                read_small(args.artifact, LIMIT),
                args.sha256,
            )
        return run_matrix(
            matrix,
            args.manifest.absolute().parent,
            bindings,
            read_small(args.input, LIMIT),
            args.output,
            junit=args.junit,
            json_report=args.json_report,
        )
    except SetupError as error:
        print(f"readback: {error}", file=sys.stderr)
    except OSError:
        print("readback: unable to read input or create output", file=sys.stderr)
    return 2
