"""A pseudo-terminal for a command that needs one, such as a prompt. POSIX only.

The command gets a terminal of its own, in a new session. Keys typed in the
user's terminal are passed on unchanged, so Ctrl-C reaches the command as an
interrupt from its own terminal. The command's output is read from `master`.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import select
import signal
import struct
import termios
import threading
import tty
from types import FrameType
from typing import Any

_STDIN = 0
_READ_BYTES = 1024
_POLL_INTERVAL_SECONDS = 0.1
_END_OF_INPUT = b"\x04"  # Ctrl-D
_DEFAULT_SIZE = os.terminal_size((80, 24))


def _user_terminal_size() -> os.terminal_size:
    for fd in (0, 1, 2):
        with contextlib.suppress(OSError):
            size = os.get_terminal_size(fd)
            if size.columns and size.lines:
                return size
    return _DEFAULT_SIZE


def _take_terminal() -> None:
    """In the child, after its session was created: make the terminal its own.

    Without this, Ctrl-C and programs that open /dev/tty would not work.
    """
    fcntl.ioctl(_STDIN, termios.TIOCSCTTY, 0)


def _accept_piped_text(terminal: int) -> None:
    """Stop the terminal from treating bytes of a file or pipe as typed keys.

    Echo would copy the input, passwords included, into the captured output.
    Lines and Ctrl-D keep their meaning, because the end of input needs them.
    """
    iflag, oflag, cflag, lflag, ispeed, ospeed, keys = termios.tcgetattr(terminal)
    iflag &= ~(termios.ICRNL | termios.IXON)
    lflag &= ~(termios.ECHO | termios.ISIG | termios.IEXTEN)
    disabled = os.fpathconf(terminal, "PC_VDISABLE").to_bytes(1, "little")
    keys[termios.VERASE] = keys[termios.VKILL] = disabled
    settings = [iflag, oflag, cflag, lflag, ispeed, ospeed, keys]
    termios.tcsetattr(terminal, termios.TCSANOW, settings)


class PseudoTerminal:
    def __init__(self) -> None:
        self.master, self._slave = os.openpty()
        if not os.isatty(_STDIN):
            _accept_piped_text(self._slave)
        self._user_settings: list[Any] | None = None
        self._previous_handler: Any = None
        self._handles_resize = False
        self._relays_input = False
        self._stopped = threading.Event()
        self._input = threading.Thread(target=self._send_input, daemon=True)
        self._resize()

    def popen_options(self) -> dict[str, Any]:
        return {
            "stdin": self._slave,
            "stdout": self._slave,
            "stderr": self._slave,
            "start_new_session": True,
            "preexec_fn": _take_terminal,
        }

    def close_unused(self) -> None:
        """Close the command's end. Output ends once no process has it open."""
        os.close(self._slave)

    def start(self, *, relay_input: bool) -> None:
        self._relays_input = relay_input
        if relay_input and os.isatty(_STDIN):
            self._user_settings = termios.tcgetattr(_STDIN)
            tty.setraw(_STDIN)
        # Python only allows signal handlers in the main thread.
        if threading.current_thread() is threading.main_thread():
            self._previous_handler = signal.signal(signal.SIGWINCH, self._on_resize)
            self._handles_resize = True
        self._input.start()

    def stop(self) -> None:
        """Give the user's terminal back. Output can still be read from `master`."""
        self._stopped.set()
        if self._input.is_alive():
            self._input.join(2 * _POLL_INTERVAL_SECONDS)
        if self._handles_resize:
            signal.signal(signal.SIGWINCH, self._previous_handler or signal.SIG_DFL)
        if self._user_settings is not None:
            with contextlib.suppress(termios.error):  # the terminal may be gone
                termios.tcsetattr(_STDIN, termios.TCSADRAIN, self._user_settings)

    def _resize(self) -> None:
        size = _user_terminal_size()
        window = struct.pack("HHHH", size.lines, size.columns, 0, 0)
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, window)

    def _on_resize(self, _signum: int, _frame: FrameType | None) -> None:
        with contextlib.suppress(OSError):
            self._resize()

    def _send_input(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            if self._relays_input:
                self._relay_input()
            # A closed pipe reports the end on every read, a terminal once per Ctrl-D.
            # Repeating it keeps a command that reads again from waiting forever.
            while not self._stopped.is_set():
                os.write(self.master, _END_OF_INPUT)
                self._stopped.wait(_POLL_INTERVAL_SECONDS)

    def _relay_input(self) -> None:
        """Pass on input until it ends or the command does.

        Waiting in short steps leaves input typed after the command for whoever
        reads next, such as the `--fix` question.
        """
        while not self._stopped.is_set():
            if not select.select([_STDIN], [], [], _POLL_INTERVAL_SECONDS)[0]:
                continue
            data = os.read(_STDIN, _READ_BYTES)
            if not data:
                return
            while data:
                data = data[os.write(self.master, data) :]
