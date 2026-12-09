"""Capture bounded stdout and clean up cooperating command trees on every exit."""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from .manifest import SetupError


def capture(
    argv: list[str], working: Path, env: dict[str, str], *, limit: int, timeout: float
) -> tuple[int, bytes]:
    if limit < 0 or timeout <= 0:
        raise ValueError("invalid execution limits")
    from ._windows_job import Job

    job = Job() if os.name == "nt" else None
    proc: subprocess.Popen[bytes] | None = None
    reader: threading.Thread | None = None
    output = bytearray()
    overflow = threading.Event()
    read_failed = threading.Event()
    deadline = time.monotonic() + timeout
    timed_out = False
    launch_failed = False
    try:
        command = (
            [sys.executable, "-I", str(Path(__file__).with_name("_worker.py")), *argv]
            if job is not None
            else argv
        )
        proc = subprocess.Popen(
            command,
            cwd=working,
            env=env,
            stdin=subprocess.PIPE if job is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if job is not None else subprocess.DEVNULL,
            start_new_session=job is None,
        )
        if job is not None:
            # The helper cannot spawn the tool until assignment has succeeded.
            job.assign(proc.pid)
            assert proc.stdin is not None
            proc.stdin.write(b"G")
            proc.stdin.close()
        assert proc.stdout is not None
        stream = proc.stdout

        def collect() -> None:
            try:
                while chunk := os.read(stream.fileno(), 4096):
                    remaining = limit - len(output)
                    output.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        overflow.set()
                        return
            except OSError:
                read_failed.set()

        reader = threading.Thread(target=collect, name="readback-stdout", daemon=True)
        reader.start()
        while proc.poll() is None:
            if overflow.wait(0.01):
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
    finally:
        # Includes successful exits: a tool must not leave background readers/writers behind.
        if job is not None:
            job.close()
        elif sys.platform != "win32" and proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc is not None:
            if proc.poll() is None:
                proc.kill()  # Also handles Windows job-assignment failure before gate release.
            proc.wait()
            if proc.stdin is not None:
                proc.stdin.close()
            if reader is not None:
                reader.join(timeout=5)
            if reader is not None and reader.is_alive():
                raise SetupError("tool retained an output pipe outside its process group")
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                with proc.stderr as control:
                    launch_failed = bool(control.read(64))
    assert proc is not None
    if launch_failed:
        raise SetupError("tool launch failed")
    if overflow.is_set():
        raise SetupError("tool stdout exceeds limit")
    if timed_out:
        raise SetupError("tool timed out")
    if read_failed.is_set():
        raise SetupError("could not read tool stdout")
    return proc.returncode, bytes(output)
