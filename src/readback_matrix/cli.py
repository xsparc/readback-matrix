"""Command-line interface for Readback Matrix."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="readback", description=__doc__)
    parser.add_argument("--version", action="version", version=version("readback-matrix"))
    parser.parse_args(argv)
    parser.print_help()
    return 0
