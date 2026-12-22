"""Subprocess runner.

How it works:

* The command runs directly from its argument list. No shell is involved, so
  spaces, quotes, `;`, `$VAR` and `*` reach the program literally.
* stdout and stderr each get their own pipe and their own reader thread.
  Both are drained at the same time, so a command that fills one pipe while
  we wait on the other cannot deadlock.
* Memory is bounded. Each stream keeps its first quarter and last three
  quarters of `max_output_bytes`; anything in between is dropped, counted,
  and marked. Errors tend to appear near the end, so the tail is kept.
* Output is echoed to the caller's streams as it arrives (when asked), so
  `wtf run` feels like running the command directly. Echo is never truncated.

Signal policy (when `forward_signals` is on, used by the CLI):

* Ctrl-C: the terminal already sends SIGINT to the child, since it shares our
  process group. WTF does not send a second one. It keeps waiting so it can
  report the child's real exit status. A second Ctrl-C sends the child
  SIGTERM, a third kills it.
* SIGTERM and SIGHUP sent to WTF are forwarded to the child.

With `pty`, the child runs in a terminal of its own (see terminal.py). Its
stdout and stderr are then one stream, recorded as stdout. Ctrl-C typed in the
terminal is only a key passed to the child; a SIGINT sent to WTF is forwarded.

Known limitations:

* On timeout only the direct child is terminated. Processes it started may
  keep running.
* Without `pty`, programs see pipes, so some disable colours or prompts.
* On Windows, `.cmd` and `.bat` wrappers (such as `npm`) are not found by
  name. WTF targets Linux first.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import FrameType
from typing import IO, Any, BinaryIO

from wtf.core.errors import ValidationError
from wtf.core.exit_codes import SIGNAL_EXIT_BASE, ExitCode
from wtf.core.models import CaptureMode, ExecutionRecord

if sys.platform != "win32":
    from wtf.capture.terminal import PseudoTerminal

PTY_SUPPORTED = sys.platform != "win32"
DEFAULT_MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MIN_MAX_OUTPUT_BYTES = 1024
DEFAULT_KILL_GRACE_SECONDS = 3.0
DEFAULT_DRAIN_TIMEOUT_SECONDS = 2.0

_CHUNK_SIZE = 64 * 1024
_POLL_INTERVAL_SECONDS = 0.1


@dataclass(frozen=True, slots=True)
class RunOptions:
    # Seconds before the command is terminated. None means no limit.
    timeout: float | None = None
    # Bytes kept per stream (stdout and stderr each).
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    # Seconds between asking the child to stop (SIGTERM) and killing it.
    kill_grace: float = DEFAULT_KILL_GRACE_SECONDS
    # Seconds to wait for output pipes to close after the child exits.
    drain_timeout: float = DEFAULT_DRAIN_TIMEOUT_SECONDS
    # Working directory. None means the current directory.
    cwd: str | None = None
    # Give the child an empty stdin instead of ours.
    stdin_devnull: bool = False
    # Install the signal handlers described in the module docstring.
    forward_signals: bool = False
    # Run the command in a pseudo-terminal. Only where PTY_SUPPORTED.
    pty: bool = False

    def __post_init__(self) -> None:
        if self.pty and not PTY_SUPPORTED:
            raise ValidationError("this system has no pseudo-terminals")
        if self.timeout is not None and not self.timeout > 0:
            raise ValidationError("timeout must be greater than 0")
        if self.max_output_bytes < MIN_MAX_OUTPUT_BYTES:
            raise ValidationError(f"max_output_bytes must be at least {MIN_MAX_OUTPUT_BYTES}")
        if self.kill_grace < 0 or self.drain_timeout < 0:
            raise ValidationError("kill_grace and drain_timeout must not be negative")


class BoundedCapture:
    """Keeps the head and tail of a byte stream within a fixed memory limit."""

    def __init__(self, limit: int) -> None:
        if limit < 2:
            raise ValidationError("capture limit must be at least 2 bytes")
        self._head_limit = limit // 4
        self._tail_limit = limit - self._head_limit
        self._head = bytearray()
        self._tail = bytearray()
        self._total = 0
        self._lock = threading.Lock()

    def add(self, chunk: bytes) -> None:
        with self._lock:
            self._total += len(chunk)
            room = self._head_limit - len(self._head)
            if room > 0:
                self._head += chunk[:room]
                chunk = chunk[room:]
            if chunk:
                self._tail += chunk
                excess = len(self._tail) - self._tail_limit
                if excess > 0:
                    del self._tail[:excess]

    @property
    def total_bytes(self) -> int:
        with self._lock:
            return self._total

    @property
    def truncated(self) -> bool:
        with self._lock:
            return self._total > len(self._head) + len(self._tail)

    def text(self) -> str:
        """Decoded output. Invalid UTF-8 becomes U+FFFD. Dropped bytes are marked."""
        with self._lock:
            head, tail, total = bytes(self._head), bytes(self._tail), self._total
        omitted = total - len(head) - len(tail)
        if omitted == 0:
            return (head + tail).decode("utf-8", errors="replace")
        return (
            head.decode("utf-8", errors="replace")
            + f"\n[wtf: {omitted} bytes omitted]\n"
            + tail.decode("utf-8", errors="replace")
        )


@dataclass(frozen=True, slots=True)
class RunResult:
    record: ExecutionRecord
    timed_out: bool = False
    # Signal that ended the child (POSIX only), when it did not exit normally.
    term_signal: int | None = None
    # Set when the command could not be started at all.
    launch_error: str | None = None
    launch_error_code: ExitCode | None = None
    # Streams still open after the child exited (held by a background process).
    incomplete_streams: tuple[str, ...] = field(default_factory=tuple)

    @property
    def wrapper_exit_code(self) -> int:
        """The status `wtf run` should exit with: the child's own, whenever it has one."""
        if self.launch_error_code is not None:
            return self.launch_error_code
        if self.timed_out:
            return ExitCode.TIMEOUT
        if self.term_signal is not None:
            return SIGNAL_EXIT_BASE + self.term_signal
        if self.record.exit_code is None:
            return ExitCode.INTERNAL
        return self.record.exit_code


class _SignalForwarder:
    """Applies the signal policy in the module docstring while a child runs."""

    def __init__(self, proc: subprocess.Popen[bytes], *, own_session: bool) -> None:
        self._proc = proc
        # The terminal only interrupts its own session; the child then needs our help.
        self._own_session = own_session
        self._previous: dict[int, Any] = {}
        self.interrupts = 0

    def install(self) -> None:
        # Python only allows signal handlers in the main thread.
        if threading.current_thread() is not threading.main_thread():
            return
        self._previous[signal.SIGINT] = signal.signal(signal.SIGINT, self._on_interrupt)
        for name in ("SIGTERM", "SIGHUP"):
            signum = getattr(signal, name, None)
            if signum is not None:
                self._previous[signum] = signal.signal(signum, self._on_terminate)

    def restore(self) -> None:
        for signum, previous in self._previous.items():
            signal.signal(signum, previous if previous is not None else signal.SIG_DFL)
        self._previous.clear()

    def _on_interrupt(self, _signum: int, _frame: FrameType | None) -> None:
        self.interrupts += 1
        if self.interrupts == 1 and self._own_session:
            self._send(signal.SIGINT)
        elif self.interrupts == 2:
            self._send(signal.SIGTERM)
        elif self.interrupts >= 3:
            self._kill()

    def _on_terminate(self, signum: int, _frame: FrameType | None) -> None:
        self._send(signum)

    def _send(self, signum: int) -> None:
        if self._proc.poll() is None:
            # OSError means the child exited in the meantime.
            with contextlib.suppress(OSError):
                self._proc.send_signal(signum)

    def _kill(self) -> None:
        if self._proc.poll() is None:
            with contextlib.suppress(OSError):
                self._proc.kill()


def _pump(stream: IO[bytes], capture: BoundedCapture, echo: BinaryIO | None) -> None:
    """Copy one pipe into its capture (and echo) until the pipe closes.

    When nobody reads our own output any more, the pipe is closed, so that the
    command finds out as it would without WTF: `yes | head -1` has to end.
    """
    fd = stream.fileno()
    while True:
        try:
            chunk = os.read(fd, _CHUNK_SIZE)
        except OSError:
            return
        if not chunk:
            return
        capture.add(chunk)
        if echo is not None:
            try:
                echo.write(chunk)
                echo.flush()
            except (OSError, ValueError):
                stream.close()
                return


def _stop(proc: subprocess.Popen[bytes], grace: float) -> None:
    """Ask the child to stop, then kill it if it has not exited after `grace` seconds."""
    try:
        proc.terminate()
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    except OSError:
        proc.wait()


def _find_program(name: str) -> str | None:
    """The program to start, or None to let the system search `PATH`.

    Windows looks beside our own Python before it looks in `PATH`, so `python`
    would not be the one of the user's virtual environment.
    """
    if sys.platform != "win32":
        return None
    program = shutil.which(name)
    if program is None or not program.lower().endswith((".exe", ".com")):
        raise FileNotFoundError(name)
    return program


def _shell_name() -> str:
    return os.path.basename(os.environ.get("SHELL", ""))


def run_command(
    argv: Sequence[str],
    options: RunOptions | None = None,
    *,
    echo_stdout: BinaryIO | None = None,
    echo_stderr: BinaryIO | None = None,
) -> RunResult:
    """Run `argv` without a shell, capture its output, and describe what happened."""
    options = options or RunOptions()
    argv = tuple(argv)
    if not argv:
        raise ValidationError("argv must not be empty")
    cwd = options.cwd or os.getcwd()
    if not os.path.isdir(cwd):
        raise ValidationError("working directory does not exist")

    started_at = datetime.now(timezone.utc)
    start = time.monotonic()

    def record(**fields: Any) -> ExecutionRecord:
        return ExecutionRecord(
            command_display=shlex.join(argv),
            argv=argv,
            working_directory=cwd,
            shell_name=_shell_name(),
            started_at=started_at,
            capture_mode=CaptureMode.PTY if options.pty else CaptureMode.SUBPROCESS,
            **fields,
        )

    def launch_failure(message: str, code: ExitCode) -> RunResult:
        if terminal is not None:
            os.close(terminal.master)
        elapsed = int((time.monotonic() - start) * 1000)
        return RunResult(
            record=record(duration_ms=elapsed),
            launch_error=message,
            launch_error_code=code,
        )

    terminal = PseudoTerminal() if options.pty else None
    streams: dict[str, Any] = {
        "stdin": subprocess.DEVNULL if options.stdin_devnull else None,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    try:
        proc = subprocess.Popen(
            list(argv),
            executable=_find_program(argv[0]),
            cwd=cwd,
            shell=False,
            close_fds=True,
            **(streams if terminal is None else terminal.popen_options()),
        )
    except FileNotFoundError:
        return launch_failure(f"command not found: {argv[0]}", ExitCode.COMMAND_NOT_FOUND)
    except PermissionError:
        return launch_failure(f"permission denied: {argv[0]}", ExitCode.CANNOT_EXECUTE)
    except OSError as exc:
        return launch_failure(f"cannot execute {argv[0]}: {exc.strerror}", ExitCode.CANNOT_EXECUTE)
    finally:
        if terminal is not None:
            terminal.close_unused()

    stdout_capture = BoundedCapture(options.max_output_bytes)
    stderr_capture = BoundedCapture(options.max_output_bytes)
    outputs: dict[str, IO[bytes]] = {}
    if terminal is not None:
        outputs["stdout"] = os.fdopen(terminal.master, "rb", buffering=0)
    else:
        assert proc.stdout is not None and proc.stderr is not None
        outputs = {"stdout": proc.stdout, "stderr": proc.stderr}
    sinks = {"stdout": (stdout_capture, echo_stdout), "stderr": (stderr_capture, echo_stderr)}
    readers = {
        name: threading.Thread(target=_pump, args=(stream, *sinks[name]), daemon=True)
        for name, stream in outputs.items()
    }
    for thread in readers.values():
        thread.start()

    forwarder = _SignalForwarder(proc, own_session=options.pty)
    timed_out = False
    deadline = start + options.timeout if options.timeout is not None else None
    try:
        if options.forward_signals:
            forwarder.install()
        if terminal is not None:
            terminal.start(relay_input=not options.stdin_devnull)
        # Poll in short steps so timeouts and signal handlers run promptly everywhere.
        while True:
            try:
                proc.wait(timeout=_POLL_INTERVAL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
            if deadline is not None and time.monotonic() >= deadline:
                timed_out = True
                _stop(proc, options.kill_grace)
                break
    finally:
        forwarder.restore()
        if terminal is not None:
            terminal.stop()
        # Never leave a child behind, even if something above raised.
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    duration_ms = int((time.monotonic() - start) * 1000)

    # The child is gone; give the readers a moment to collect what is left.
    drain_deadline = time.monotonic() + options.drain_timeout
    incomplete: list[str] = []
    for name, thread in readers.items():
        thread.join(max(0.0, drain_deadline - time.monotonic()))
        if thread.is_alive():
            incomplete.append(name)
    for name, stream in outputs.items():
        if name not in incomplete:
            stream.close()

    returncode = proc.returncode
    exit_code: int | None = returncode
    term_signal: int | None = None
    if returncode < 0:  # POSIX: killed by signal -returncode
        exit_code, term_signal = None, -returncode
    if timed_out:
        exit_code = None  # whatever status it ended with, it did not finish on its own

    return RunResult(
        record=record(
            duration_ms=duration_ms,
            exit_code=exit_code,
            stdout_text=stdout_capture.text(),
            stderr_text=stderr_capture.text(),
            stdout_truncated=stdout_capture.truncated or "stdout" in incomplete,
            stderr_truncated=stderr_capture.truncated or "stderr" in incomplete,
            stdout_bytes=stdout_capture.total_bytes,
            stderr_bytes=stderr_capture.total_bytes,
        ),
        timed_out=timed_out,
        term_signal=term_signal,
        incomplete_streams=tuple(incomplete),
    )
