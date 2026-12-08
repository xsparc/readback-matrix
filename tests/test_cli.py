import subprocess


def test_installed_entry_point() -> None:
    result = subprocess.run(["readback", "--version"], check=True, capture_output=True, text=True)
    assert result.stdout.strip() == "0.1.0"


def test_unknown_command_fails() -> None:
    result = subprocess.run(["readback", "unknown"], check=False, capture_output=True, text=True)
    assert result.returncode == 2
