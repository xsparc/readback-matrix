"""Windows launch gate: the parent assigns this process to a job before release."""

import subprocess
import sys


def main() -> int:
    if sys.stdin.buffer.read(1) != b"G":
        return 125
    try:
        return subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        # This pipe belongs to the supervisor, never to the tool's payload.
        sys.stderr.buffer.write(b"launch failed")
        return 125


if __name__ == "__main__":
    raise SystemExit(main())
