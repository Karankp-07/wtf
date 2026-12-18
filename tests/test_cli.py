import re
import subprocess
import sys
from pathlib import Path

import pytest

from wtf import __version__
from wtf.cli import main
from wtf.core.exit_codes import ExitCode


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == ExitCode.SUCCESS
    assert capsys.readouterr().out.strip() == f"wtf {__version__}"


def test_help_lists_all_initial_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    for sub in ("run", "diagnose", "explain", "rules", "config", "doctor"):
        assert sub in out, sub


def test_no_subcommand_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == ExitCode.USAGE
    assert "usage" in capsys.readouterr().err


def test_unknown_option_is_usage_error() -> None:
    assert main(["--bogus"]) == ExitCode.USAGE


@pytest.mark.parametrize("argv", [["run"], ["run", "--"]])
def test_run_without_command_is_usage_error(argv: list[str]) -> None:
    assert main(argv) == ExitCode.USAGE


# Unimplemented subcommands must never pretend to succeed.
def test_run_is_not_implemented(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", "make", "build"]) == ExitCode.NOT_IMPLEMENTED
    assert "not implemented" in capsys.readouterr().err


def test_run_passes_option_like_args_after_double_dash() -> None:
    assert main(["run", "--", "ls", "-la", "--color=never"]) == ExitCode.NOT_IMPLEMENTED


def test_diagnose_requires_existing_file(tmp_path: Path) -> None:
    assert main(["diagnose", "--input", str(tmp_path / "missing.log")]) == ExitCode.USAGE
    log = tmp_path / "build.log"
    log.write_text("error: something\n")
    assert main(["diagnose", "--input", str(log)]) == ExitCode.NOT_IMPLEMENTED


def test_nested_subcommands_are_required() -> None:
    assert main(["rules"]) == ExitCode.USAGE
    assert main(["config"]) == ExitCode.USAGE


@pytest.mark.parametrize(
    "argv", [["rules", "list"], ["config", "show"], ["doctor"], ["explain", "--last"]]
)
def test_stub_subcommands_report_not_implemented(argv: list[str]) -> None:
    assert main(argv) == ExitCode.NOT_IMPLEMENTED


def test_module_entrypoint_returns_exit_code() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "--version"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"wtf {__version__}"

    result = subprocess.run(
        [sys.executable, "-m", "wtf", "doctor"], capture_output=True, text=True, check=False
    )
    assert result.returncode == ExitCode.NOT_IMPLEMENTED


def test_wtf_error_maps_to_its_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from wtf import cli
    from wtf.core.errors import SchemaError

    def fail(_argv: object) -> int:
        raise SchemaError("rules.git.match", "expected an object")

    monkeypatch.setattr(cli, "main", fail)
    assert cli.run_guarded([]) == ExitCode.DATA_ERROR
    assert "rules.git.match" in capsys.readouterr().err


def test_unexpected_exception_is_internal_error_without_details(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from wtf import cli

    def crash(_argv: object) -> int:
        raise RuntimeError("token=ghp_SECRET")

    monkeypatch.setattr(cli, "main", crash)
    assert cli.run_guarded([]) == ExitCode.INTERNAL
    err = capsys.readouterr().err
    assert "RuntimeError" in err
    assert "ghp_SECRET" not in err
