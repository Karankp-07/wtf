"""`wtf run --pty`, with the test acting as the user's terminal where it matters."""

import io
import os
import select
import signal
import struct
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from wtf.capture import PTY_SUPPORTED, RunOptions, RunResult, run_command
from wtf.cli import main
from wtf.core.exit_codes import ExitCode
from wtf.core.models import CaptureMode

if sys.platform != "win32":
    import fcntl
    import termios

needs_pty = pytest.mark.skipif(not PTY_SUPPORTED, reason="no pseudo-terminals")

PROMPT = "name = input('Name? '); print('Hello ' + name); raise SystemExit(4)"


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def options(timeout: float = 30) -> RunOptions:
    return RunOptions(pty=True, stdin_devnull=True, timeout=timeout)


def set_width(terminal: int, columns: int) -> None:
    fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 30, columns, 0, 0))


def read_until(fd: int, text: bytes, seconds: float = 20) -> bytes:
    """Read what WTF shows until `text` appears."""
    seen = b""
    deadline = time.monotonic() + seconds
    while text not in seen:
        assert time.monotonic() < deadline, f"no {text!r} in {seen!r}"
        if select.select([fd], [], [], 0.1)[0]:
            seen += os.read(fd, 4096)
    return seen


@pytest.mark.skipif(PTY_SUPPORTED, reason="only without pseudo-terminals")
def test_unsupported_system_is_a_usage_error() -> None:
    assert main(["run", "--pty", "--", *py("pass")]) == ExitCode.USAGE


@needs_pty
def test_command_sees_a_terminal_and_its_status_is_kept() -> None:
    script = """
import os, sys
print([os.isatty(fd) for fd in (0, 1, 2)], os.getsid(0) == os.getpid())
print("to stderr", file=sys.stderr)
os.close(os.open("/dev/tty", os.O_RDWR))
sys.exit(3)
"""
    result = run_command(py(script), options())
    assert result.wrapper_exit_code == 3
    assert result.record.capture_mode is CaptureMode.PTY
    assert result.record.stdout_text.split("\r\n")[:2] == ["[True, True, True] True", "to stderr"]
    assert result.record.stderr_text == ""
    assert result.incomplete_streams == ()


@needs_pty
def test_all_output_is_captured() -> None:
    result = run_command(py("for i in range(50000): print(i)"), options())
    assert result.record.stdout_text.split() == [str(i) for i in range(50000)]


@needs_pty
def test_end_of_input_reaches_the_command() -> None:
    script = "import sys; print([sys.stdin.read() for _ in range(3)])"
    result = run_command(py(script), options())
    assert "['', '', '']" in result.record.stdout_text


@needs_pty
def test_timeout_and_missing_command() -> None:
    assert run_command(py("import time; time.sleep(30)"), options(0.5)).timed_out
    missing = run_command(["wtf-definitely-not-a-command"], options())
    assert missing.wrapper_exit_code == ExitCode.COMMAND_NOT_FOUND


@needs_pty
@pytest.mark.parametrize(
    ("script", "piped", "shown", "status"),
    [
        (PROMPT, b"alex\n", b"Hello alex", 4),
        ("import sys; print(repr(sys.stdin.read()))", b"no newline", b"'no newline'", 0),
    ],
)
def test_piped_input_is_passed_on(script: str, piped: bytes, shown: bytes, status: int) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "run", "--pty", "--", *py(script)],
        input=piped,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert shown in result.stdout
    assert result.returncode == status


@needs_pty
def test_piped_input_is_neither_echoed_nor_treated_as_keys() -> None:
    # Ctrl-C, Ctrl-S, Ctrl-U, Ctrl-V and backspace, then a carriage return
    piped = b"a\x03b\x13c\x15d\x16e\x7ff\r\n"
    script = "import sys; print(sys.stdin.buffer.read().hex())"
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "run", "--pty", "--", *py(script)],
        input=piped,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.stdout.strip() == piped.hex().encode()


@needs_pty
def test_a_fix_gets_no_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """In a terminal, git would start the pager that the repository's settings name."""
    used: list[bool] = []

    def spy(argv: Sequence[str], options: RunOptions, **echo: Any) -> RunResult:
        used.append(options.pty)
        return run_command(argv, options, **echo)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("wtf.commands.run_command", spy)
    monkeypatch.setattr(sys, "stdin", io.StringIO("mkdir out\ny\n"))
    needs_folder = py("import os, sys; sys.exit(not os.path.isdir('out'))")
    assert main(["run", "--pty", "--fix", "--", *needs_folder]) == 0
    assert used == [True, False, True]


@needs_pty
def test_sigint_to_wtf_is_forwarded() -> None:
    child = "import time; print('ready', flush=True); time.sleep(30)"
    with subprocess.Popen(
        [sys.executable, "-m", "wtf", "run", "--pty", "--", *py(child)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as wtf:
        try:
            assert wtf.stdout is not None
            assert wtf.stdout.readline().strip() == b"ready"
            wtf.send_signal(signal.SIGINT)
            assert wtf.wait(timeout=10) == 128 + signal.SIGINT
        finally:
            if wtf.poll() is None:
                wtf.kill()


@needs_pty
def test_interactive_session(tmp_path: Path) -> None:
    """A prompt, a resize and Ctrl-C, typed in a real terminal."""
    script = tmp_path / "session.py"
    script.write_text(
        """
import os, signal, time
resized = []
signal.signal(signal.SIGWINCH, lambda *_: resized.append(1))
print("size", os.get_terminal_size().columns)
print("Hello " + input("Name? "))
while not resized:
    time.sleep(0.01)
print("resized to", os.get_terminal_size().columns, flush=True)
try:
    time.sleep(30)
except KeyboardInterrupt:
    print("interrupted")
    raise SystemExit(5)
""",
        "utf-8",
    )
    user, terminal = os.openpty()
    set_width(terminal, 100)
    settings = termios.tcgetattr(terminal)
    with subprocess.Popen(
        [sys.executable, "-m", "wtf", "run", "--pty", "--", sys.executable, str(script)],
        stdin=terminal,
        stdout=terminal,
        stderr=terminal,
    ) as wtf:
        try:
            assert b"size 100" in read_until(user, b"Name? ")
            os.write(user, b"alex\r")
            read_until(user, b"Hello alex")
            set_width(terminal, 60)
            wtf.send_signal(signal.SIGWINCH)  # the kernel only tells a session's own terminal
            read_until(user, b"resized to 60")
            os.write(user, b"\x03")
            read_until(user, b"interrupted")
            read_until(user, b"exited with status 5")
            assert wtf.wait(timeout=10) == 5
            assert termios.tcgetattr(terminal) == settings
        finally:
            if wtf.poll() is None:
                wtf.kill()
            os.close(user)
            os.close(terminal)
