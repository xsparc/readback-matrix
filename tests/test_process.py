import ctypes
import os
import signal
import sys
import time
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

import pytest

from readback_matrix.manifest import SetupError
from readback_matrix.process import capture


def execute(root: Path, code: str, *, limit: int = 1024, timeout: float = 5) -> tuple[int, bytes]:
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH") if k in os.environ}
    return capture([sys.executable, "-I", "-c", code], root, env, limit=limit, timeout=timeout)


@pytest.mark.parametrize("size", [0, 1, 1024])
def test_exact_output_bound_and_exit_status(tmp_path: Path, size: int) -> None:
    code, output = execute(
        tmp_path, f"import sys; sys.stdout.buffer.write(b'x'*{size}); sys.exit(7)"
    )
    assert (code, output) == (7, b"x" * size)
    assert not (tmp_path / "stdout.bin").exists()


@pytest.mark.parametrize("hang", [False, True])
def test_overflow_fails_even_if_writer_exits_immediately(tmp_path: Path, hang: bool) -> None:
    code = "import os,time; os.write(1,b'x'*1025)" + ("; time.sleep(60)" if hang else "")
    with pytest.raises(SetupError, match="stdout exceeds limit"):
        execute(tmp_path, code)


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        api.WaitForSingleObject.restype = wintypes.DWORD
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = api.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return bool(api.WaitForSingleObject(handle, 0) == 0x102)
        finally:
            api.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Linux may briefly retain an already-terminated orphan as a zombie.
    stat = Path(f"/proc/{pid}/stat")
    try:
        return not (stat.is_file() and stat.read_text().split(") ", 1)[1].startswith("Z "))
    except FileNotFoundError:
        return False


@pytest.mark.parametrize("mode", ["timeout", "overflow", "success"])
def test_descendants_are_stopped_on_every_exit(tmp_path: Path, mode: str) -> None:
    child = (
        "import os,pathlib,time; "
        "pathlib.Path('child.pid').write_text(str(os.getpid())); time.sleep(60)"
    )
    code = (
        "import subprocess,sys,pathlib,time,os; "
        f"p=subprocess.Popen([sys.executable,'-I','-c',{child!r}]); "
        "\nwhile not pathlib.Path('child.pid').exists(): time.sleep(.01)\n"
    )
    code += {
        "timeout": "time.sleep(60)",
        "overflow": "os.write(1,b'x'*1025); time.sleep(60)",
        "success": "print('complete')",
    }[mode]
    try:
        if mode == "success":
            assert execute(tmp_path, code)[1] in (b"complete\n", b"complete\r\n")
        else:
            message = "timed out" if mode == "timeout" else "stdout exceeds limit"
            with pytest.raises(SetupError, match=message):
                execute(tmp_path, code, timeout=2)
        pid = int((tmp_path / "child.pid").read_text())
        deadline = time.monotonic() + 3
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not alive(pid), "descendant survived supervisor cleanup"
    finally:
        marker = tmp_path / "child.pid"
        if marker.exists() and alive(pid := int(marker.read_text())):
            os.kill(pid, signal.SIGTERM)


@pytest.mark.skipif(os.name != "nt", reason="Windows job assignment contract")
def test_failed_assignment_never_releases_payload(tmp_path: Path) -> None:
    from readback_matrix._windows_job import Job

    with patch.object(Job, "assign", side_effect=OSError("assignment refused")):
        with pytest.raises(OSError, match="assignment refused"):
            execute(tmp_path, "import pathlib; pathlib.Path('unexpected').write_text('ran')")
    assert not (tmp_path / "unexpected").exists()


def test_launch_failure_is_not_a_reader_verdict(tmp_path: Path) -> None:
    with pytest.raises((OSError, SetupError)):
        capture([str(tmp_path / "missing.exe")], tmp_path, {}, limit=1, timeout=5)
