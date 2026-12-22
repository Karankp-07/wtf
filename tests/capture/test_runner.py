"""Process correctness tests for the subprocess runner."""

import io
import json
import os
import signal
import subprocess
import sys
import time
import venv
from pathlib import Path

import pytest

from wtf.capture.runner import BoundedCapture, RunOptions, run_command
from wtf.core.errors import ValidationError
from wtf.core.exit_codes import ExitCode

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX signals")


def py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def opts(**kwargs: object) -> RunOptions:
    kwargs.setdefault("stdin_devnull", True)
    kwargs.setdefault("timeout", 60)  # a safety net: a hung test fails instead of hanging
    return RunOptions(**kwargs)  # type: ignore[arg-type]


# Exit status


@pytest.mark.parametrize("status", [0, 1, 3, 255])
def test_exit_status_is_preserved(status: int) -> None:
    result = run_command(py(f"import sys; sys.exit({status})"), opts())
    assert result.record.exit_code == status
    assert result.wrapper_exit_code == status
    assert not result.timed_out


def test_record_metadata(tmp_path: Path) -> None:
    argv = py("import os; print(os.getcwd())")
    result = run_command(argv, opts(cwd=str(tmp_path)))
    record = result.record
    assert record.argv == tuple(argv)
    assert record.started_at.tzinfo is not None
    assert record.duration_ms >= 0
    assert record.working_directory == str(tmp_path)
    assert os.path.samefile(record.stdout_text.strip(), tmp_path)


# Separate streams and no deadlock


def test_stdout_and_stderr_are_kept_separate() -> None:
    script = "import sys; print('to-out'); print('to-err', file=sys.stderr)"
    record = run_command(py(script), opts()).record
    assert record.stdout_text.strip() == "to-out"
    assert record.stderr_text.strip() == "to-err"


def test_large_simultaneous_output_does_not_deadlock() -> None:
    # 5 MiB on each stream, interleaved. Reading one pipe to the end before the
    # other would block forever once the other pipe's buffer fills.
    script = (
        "import sys\n"
        "out, err = b'o' * 65536, b'e' * 65536\n"
        "for _ in range(80):\n"
        "    sys.stdout.buffer.write(out); sys.stderr.buffer.write(err)\n"
    )
    result = run_command(py(script), opts(max_output_bytes=16 * 1024 * 1024))
    record = result.record
    assert not result.timed_out
    assert record.exit_code == 0
    assert record.stdout_bytes == record.stderr_bytes == 80 * 65536
    assert len(record.stdout_text) == len(record.stderr_text) == 80 * 65536
    assert not record.stdout_truncated and not record.stderr_truncated


# Bounded capture


def test_output_beyond_the_cap_is_truncated_and_marked() -> None:
    script = "import sys; sys.stdout.write('START' + 'x' * 3_000_000 + 'END')"
    record = run_command(py(script), opts(max_output_bytes=1024 * 1024)).record
    assert record.stdout_truncated
    assert record.stdout_bytes == 3_000_008
    assert record.stdout_text.startswith("START")
    assert record.stdout_text.endswith("END")  # the tail, where errors usually are
    assert "bytes omitted]" in record.stdout_text
    assert len(record.stdout_text) < 1024 * 1024 + 100


def test_echo_receives_everything_even_when_capture_truncates() -> None:
    echo = io.BytesIO()
    script = "import sys; sys.stdout.write('y' * 200_000)"
    result = run_command(py(script), opts(max_output_bytes=4096), echo_stdout=echo)
    assert result.record.stdout_truncated
    assert echo.getvalue() == b"y" * 200_000


def test_invalid_utf8_is_replaced_not_fatal() -> None:
    record = run_command(py("import sys; sys.stdout.buffer.write(b'ok\\xff')"), opts()).record
    assert record.stdout_text == "ok�"


class TestBoundedCapture:
    def test_keeps_head_and_tail(self) -> None:
        capture = BoundedCapture(8)  # head 2 bytes, tail 6 bytes
        capture.add(b"abcdefghijkl")
        assert capture.truncated
        assert capture.total_bytes == 12
        assert capture.text() == "ab\n[wtf: 4 bytes omitted]\nghijkl"

    @pytest.mark.parametrize("chunk_size", [1, 2, 3, 5, 7, 100])
    def test_chunking_does_not_change_the_result(self, chunk_size: int) -> None:
        data = bytes(range(256)) * 4
        whole = BoundedCapture(64)
        whole.add(data)
        pieces = BoundedCapture(64)
        for i in range(0, len(data), chunk_size):
            pieces.add(data[i : i + chunk_size])
        assert pieces.text() == whole.text()
        assert pieces.total_bytes == whole.total_bytes == len(data)

    def test_exactly_at_limit_is_not_truncated(self) -> None:
        capture = BoundedCapture(8)
        capture.add(b"12345678")
        assert not capture.truncated
        assert capture.text() == "12345678"


# Timeout and signals


def test_timeout_terminates_the_child() -> None:
    start = time.monotonic()
    result = run_command(py("import time; time.sleep(30)"), opts(timeout=0.5, kill_grace=1))
    assert result.timed_out
    assert result.record.exit_code is None
    assert result.wrapper_exit_code == ExitCode.TIMEOUT
    assert time.monotonic() - start < 10


@posix_only
def test_timeout_kills_a_child_that_ignores_sigterm() -> None:
    script = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"
    start = time.monotonic()
    result = run_command(py(script), opts(timeout=0.5, kill_grace=0.5))
    assert result.timed_out
    assert time.monotonic() - start < 10


@posix_only
def test_child_killed_by_signal_reports_128_plus_n() -> None:
    script = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
    result = run_command(py(script), opts())
    assert result.term_signal == signal.SIGTERM
    assert result.record.exit_code is None
    assert result.wrapper_exit_code == 128 + signal.SIGTERM


@posix_only
def test_sigterm_to_wtf_is_forwarded_to_the_child() -> None:
    child = "import time; print('ready', flush=True); time.sleep(30)"
    # The with block closes both pipes; the finally kills wtf if an assertion
    # fails, so leaving the block never waits on a still-running process.
    with subprocess.Popen(
        [sys.executable, "-m", "wtf", "run", "--", *py(child)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
    ) as wtf:
        try:
            assert wtf.stdout is not None
            assert wtf.stdout.readline().strip() == b"ready"
            wtf.send_signal(signal.SIGTERM)
            assert wtf.wait(timeout=10) == 128 + signal.SIGTERM
        finally:
            if wtf.poll() is None:
                wtf.kill()


# Arguments and launch errors


def test_arguments_are_passed_literally() -> None:
    args = ["a b", "", "$HOME", "; rm -rf /", "*", "`id`", "it's", '"quoted"', "tab\there", "é中"]
    script = "import json, sys; print(json.dumps(sys.argv[1:]))"
    record = run_command([*py(script), *args], opts()).record
    assert json.loads(record.stdout_text) == args


def test_program_comes_from_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not from the folder of the Python that runs WTF, where Windows looks first."""
    venv.create(tmp_path, with_pip=False)
    programs = tmp_path / ("Scripts" if os.name == "nt" else "bin")
    monkeypatch.setenv("PATH", str(programs), prepend=os.pathsep)
    result = run_command(["python", "-c", "import sys; print(sys.prefix)"], opts())
    assert os.path.samefile(result.record.stdout_text.strip(), tmp_path)


def test_command_not_found() -> None:
    result = run_command(["wtf-definitely-not-a-command"], opts())
    assert result.launch_error is not None
    assert "command not found" in result.launch_error
    assert result.wrapper_exit_code == ExitCode.COMMAND_NOT_FOUND
    assert result.record.exit_code is None


@posix_only
def test_non_executable_file_cannot_execute(tmp_path: Path) -> None:
    script = tmp_path / "script.sh"
    script.write_text("#!/bin/sh\necho hi\n")
    script.chmod(0o644)
    result = run_command([str(script)], opts())
    assert result.wrapper_exit_code == ExitCode.CANNOT_EXECUTE


def test_empty_argv_is_rejected() -> None:
    with pytest.raises(ValidationError):
        run_command([], opts())


def test_missing_working_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="working directory"):
        run_command(py("pass"), opts(cwd=str(tmp_path / "nope")))


@pytest.mark.parametrize(
    "kwargs",
    [{"timeout": 0}, {"timeout": -1}, {"max_output_bytes": 10}, {"kill_grace": -1}],
)
def test_invalid_options_are_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RunOptions(**kwargs)  # type: ignore[arg-type]
