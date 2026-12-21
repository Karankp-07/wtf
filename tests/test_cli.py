import re
import subprocess
import sys
from pathlib import Path

import pytest

from wtf import __version__, cli
from wtf.cli import main
from wtf.core.errors import SchemaError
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


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_run_returns_child_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["run", "--", *_py("import sys; print('hello'); sys.exit(3)")])
    assert code == 3
    captured = capsys.readouterr()
    assert "hello" in captured.out  # echoed live
    assert "[runner] command exited with status 3" in captured.err
    assert "M6" in captured.err  # diagnosis honestly reported as not available yet


def test_run_success_is_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", *_py("pass")]) == ExitCode.SUCCESS
    assert "status 0" in capsys.readouterr().err


def test_run_passes_option_like_args_to_the_child(capsys: pytest.CaptureFixture[str]) -> None:
    script = "import json, sys; print(json.dumps(sys.argv[1:]))"
    assert main(["run", "--", *_py(script), "-la", "--color=never", "--"]) == 0
    assert '["-la", "--color=never", "--"]' in capsys.readouterr().out


def test_run_no_echo(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--no-echo", "--", *_py("print('quiet please')")]) == 0
    assert "quiet please" not in capsys.readouterr().out


def test_run_timeout(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["run", "--timeout", "0.5", "--", *_py("import time; time.sleep(30)")])
    assert code == ExitCode.TIMEOUT
    assert "timed out" in capsys.readouterr().err


def test_run_reports_truncation(capsys: pytest.CaptureFixture[str]) -> None:
    script = "import sys; sys.stdout.write('x' * 5000)"
    argv = ["run", "--no-echo", "--max-output-bytes", "1024", "--", *_py(script)]
    assert main(argv) == 0
    assert "stdout truncated" in capsys.readouterr().err


def test_run_command_not_found(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", "wtf-no-such-command-xyz"]) == ExitCode.COMMAND_NOT_FOUND
    assert "command not found" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--timeout", "0", "--", "x"],
        ["run", "--timeout", "abc", "--", "x"],
        ["run", "--max-output-bytes", "10", "--", "x"],
    ],
)
def test_run_rejects_bad_options(argv: list[str]) -> None:
    assert main(argv) == ExitCode.USAGE


def test_diagnose_requires_existing_file(tmp_path: Path) -> None:
    assert main(["diagnose", "--input", str(tmp_path / "missing.log")]) == ExitCode.USAGE
    log = tmp_path / "build.log"
    log.write_text("error: something\n")
    assert main(["diagnose", "--input", str(log)]) == ExitCode.NOT_IMPLEMENTED


def test_nested_subcommands_are_required() -> None:
    assert main(["rules"]) == ExitCode.USAGE
    assert main(["config"]) == ExitCode.USAGE


@pytest.mark.parametrize("argv", [["config", "show"], ["doctor"], ["explain", "--last"]])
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
    def fail(_argv: object) -> int:
        raise SchemaError("rules.git.match", "expected an object")

    monkeypatch.setattr(cli, "main", fail)
    assert cli.run_guarded([]) == ExitCode.DATA_ERROR
    assert "rules.git.match" in capsys.readouterr().err


def test_unexpected_exception_is_internal_error_without_details(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def crash(_argv: object) -> int:
        raise RuntimeError("token=ghp_SECRET")

    monkeypatch.setattr(cli, "main", crash)
    assert cli.run_guarded([]) == ExitCode.INTERNAL
    err = capsys.readouterr().err
    assert "RuntimeError" in err
    assert "ghp_SECRET" not in err


def test_rules_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["rules", "list"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert out.splitlines()[0].split() == ["ID", "CATEGORY", "TITLE"]
    assert "compiler.missing_header" in out
    assert "11 built-in rules (rule format version 1)" in out
