import io
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.privacy.synthetic import fake_secret
from wtf import cli, history, paths
from wtf.core.exit_codes import ExitCode
from wtf.core.models import CaptureMode


def record(monkeypatch: pytest.MonkeyPatch, command: str, started: int = 1_700_000_000) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(command))
    return cli.run_guarded(["hook", "record", "--status", "2", "--started", str(started)])


def test_failed_command_is_recorded_and_shown(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert record(monkeypatch, "make build\n") == ExitCode.SUCCESS
    saved = history.load_command(paths.state_dir())
    assert saved.capture_mode is CaptureMode.SHELL_METADATA
    assert saved.started_at == datetime.fromtimestamp(1_700_000_000, timezone.utc)
    assert (saved.command_display, saved.argv, saved.exit_code) == ("make build", (), 2)
    assert (saved.stdout_text, saved.stderr_text) == ("", "")

    assert cli.main(["hook", "last"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert "Command:  make build" in out
    assert "Status:   2" in out
    assert "output was not recorded" in out


def test_secrets_are_redacted_before_saving(
    monkeypatch: pytest.MonkeyPatch, isolated_home: Path
) -> None:
    secret = fake_secret("hook", length=20)
    record(monkeypatch, f"deploy --token {secret} && export API_KEY={secret}")
    (saved,) = (isolated_home / "state").rglob("*.json")
    assert secret not in saved.read_text()
    assert "[REDACTED_TOKEN]" in saved.read_text()


def test_a_clock_in_the_future_gives_no_negative_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    assert record(monkeypatch, "make", started=4_000_000_000) == ExitCode.SUCCESS
    assert history.load_command(paths.state_dir()).duration_ms == 0


@pytest.mark.parametrize("command", ["", "  \n", "wtf run -- make"])
def test_empty_and_own_commands_are_not_recorded(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert record(monkeypatch, command) == ExitCode.SUCCESS
    assert cli.run_guarded(["hook", "last"]) == ExitCode.NO_INPUT


def test_nothing_is_recorded_when_history_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    path = paths.config_file()
    path.parent.mkdir(parents=True)
    path.write_text("[history]\nsave_last = false")
    record(monkeypatch, "make")
    assert cli.run_guarded(["hook", "last"]) == ExitCode.NO_INPUT


def test_script_is_printed_without_carriage_returns() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "hook", "bash"], capture_output=True, check=True
    )
    assert b"__wtf_prompt" in result.stdout
    assert b"\r" not in result.stdout


@pytest.mark.skipif(os.name != "posix", reason="runs an interactive bash")
def test_hook_in_an_interactive_bash(isolated_home: Path) -> None:
    session = """
PROMPT_COMMAND='echo "kept=$?"'
eval "$(wtf hook bash)"
eval "$(wtf hook bash)"
(exit 7)

true
echo "installed: $PROMPT_COMMAND"
exit 0
"""
    result = subprocess.run(
        ["bash", "--norc", "--noprofile", "-i"],
        input=session,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
            "HISTFILE": "",
        },
        check=False,
        timeout=60,
    )
    assert "kept=7" in result.stdout  # the hook does not disturb $?
    assert 'installed: __wtf_prompt; echo "kept=$?"' in result.stdout  # installed once
    saved = isolated_home / "state" / "wtf" / "last_command.json"
    deadline = time.monotonic() + 10
    while not saved.exists() and time.monotonic() < deadline:
        time.sleep(0.05)  # the hook records in the background
    command = history.load_command(paths.state_dir())
    assert (command.command_display, command.exit_code) == ("(exit 7)", 7)
