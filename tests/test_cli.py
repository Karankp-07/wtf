import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.llm.fake_ollama import serve
from tests.privacy.synthetic import fake_secret
from wtf import __version__, cli, paths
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
    assert "[diagnosis] no rule matched" in captured.err


def test_run_success_is_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", *_py("pass")]) == ExitCode.SUCCESS
    err = capsys.readouterr().err
    assert "status 0" in err
    assert "[diagnosis]" not in err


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
    err = capsys.readouterr().err
    assert "could not start command" in err
    assert "rule: shell.command_not_found" in err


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


def test_nested_subcommands_are_required() -> None:
    assert main(["rules"]) == ExitCode.USAGE
    assert main(["config"]) == ExitCode.USAGE


def test_module_entrypoint_returns_exit_code() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "--version"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"wtf {__version__}"

    result = subprocess.run(
        [sys.executable, "-m", "wtf", "--bogus"], capture_output=True, text=True, check=False
    )
    assert result.returncode == ExitCode.USAGE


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


MISSING_MODULE = _py("import wtf_no_such_module")


def test_run_diagnoses_a_failure(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--", *MISSING_MODULE]) == 1
    err = capsys.readouterr().err
    assert "rule: python.module_missing" in err
    assert "Python could not import wtf_no_such_module" in err


def test_run_json_keeps_stdout_machine_readable(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["run", "--json", "--", *_py("print('build log'); import wtf_no_such_module")])
    assert code == 1
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["exit_status"] == 1
    assert report["diagnoses"][0]["rule_id"] == "python.module_missing"
    assert "build log" in captured.err


def test_run_json_on_success_has_no_diagnosis(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--json", "--", *_py("print('KeyError: 1')")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["exit_status"], report["diagnoses"]) == (0, [])


def test_secrets_reach_neither_the_report_nor_the_saved_file(
    capsys: pytest.CaptureFixture[str], isolated_home: Path
) -> None:
    secret = fake_secret("cli", length=20)
    script = "import sys; sys.exit('Error: login failed, password=' + sys.argv[2])"
    assert main(["run", "--no-echo", "--", *_py(script), "--password", secret]) == 1
    assert main(["explain", "--last"]) == 0
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err
    assert "password=[REDACTED_PASSWORD]" in captured.out
    (saved,) = (isolated_home / "state").rglob("*.json")
    assert secret not in saved.read_text()


def test_diagnose_a_saved_log(capsys: pytest.CaptureFixture[str]) -> None:
    log = Path(__file__).parent / "fixtures" / "logs" / "gcc_missing_header.log"
    assert main(["diagnose", "--input", str(log)]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert "rule: compiler.missing_header" in out
    assert main(["diagnose", "--input", str(log), "--json"]) == ExitCode.SUCCESS
    assert json.loads(capsys.readouterr().out)["source"] == log.name


def test_diagnose_bounds_large_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    configure("[capture]\nmax_output_bytes = 1024")
    log = tmp_path / "big.log"
    log.write_text("x\n" * 100_000 + "ModuleNotFoundError: No module named 'yaml'\n")
    assert main(["diagnose", "--input", str(log)]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert "output was truncated" in out
    assert "rule: python.module_missing" in out


def test_explain_last_shows_the_saved_report(capsys: pytest.CaptureFixture[str]) -> None:
    main(["run", "--no-echo", "--", *MISSING_MODULE])
    capsys.readouterr()
    assert main(["explain", "--last"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert out.startswith("Last failure: ")
    assert "Reduced output:" in out
    assert main(["explain", "--last", "--json"]) == ExitCode.SUCCESS
    assert json.loads(capsys.readouterr().out)["report_version"] == 1


def configure(text: str) -> None:
    path = paths.config_file()
    path.parent.mkdir(parents=True)
    path.write_text(text)


def test_saving_can_be_turned_off(capsys: pytest.CaptureFixture[str]) -> None:
    configure("[history]\nsave_last = false")
    main(["run", "--", *MISSING_MODULE])
    assert cli.run_guarded(["explain", "--last"]) == ExitCode.NO_INPUT
    assert "no diagnosis has been saved" in capsys.readouterr().err


def test_failing_to_save_does_not_change_the_exit_status(
    capsys: pytest.CaptureFixture[str], isolated_home: Path
) -> None:
    (isolated_home / "state").write_text("a file where the folder should be")
    assert main(["run", "--", *MISSING_MODULE]) == 1
    assert "[history] could not save" in capsys.readouterr().err


def test_bad_config_stops_before_the_command_runs(tmp_path: Path) -> None:
    configure("[capture]\ntimeout = -1")
    marker = tmp_path / "ran"
    script = f"open({str(marker)!r}, 'w').close()"
    assert cli.run_guarded(["run", "--", *_py(script)]) == ExitCode.DATA_ERROR
    assert not marker.exists()


def test_config_supplies_the_timeout() -> None:
    configure("[capture]\ntimeout = 0.5")
    assert main(["run", "--", *_py("import time; time.sleep(30)")]) == ExitCode.TIMEOUT


def test_mask_paths_applies_to_reports(capsys: pytest.CaptureFixture[str]) -> None:
    configure("[privacy]\nmask_paths = true")
    script = "import os, sys; sys.exit('Error: failed in ' + os.getcwd())"
    assert main(["run", "--no-echo", "--", *_py(script)]) == 1
    err = capsys.readouterr().err
    assert "[PROJECT]" in err
    assert str(Path.cwd()) not in err


def test_config_show(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "show"]) == ExitCode.SUCCESS
    assert "using defaults" in capsys.readouterr().out
    configure("[capture]\ntimeout = 5")
    assert main(["config", "show"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert "using defaults" not in out
    assert "timeout = 5.0" in out


def test_unprintable_characters_do_not_break_the_exit_status() -> None:
    script = "import sys; sys.stdout.buffer.write('Error: \\u2603'.encode()); sys.exit(3)"
    result = subprocess.run(
        [sys.executable, "-m", "wtf", "run", "--no-echo", "--", *_py(script)],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        check=False,
    )
    assert result.returncode == 3
    assert b"Error: \\u2603" in result.stderr


UNKNOWN_FAILURE = _py("import sys; sys.exit('Error: frobnicator exploded, password=hunter22')")


def test_model_is_asked_when_no_rule_matches(capsys: pytest.CaptureFixture[str]) -> None:
    with serve() as ollama:
        configure(f'[llm]\nenabled = true\nmodel = "demo"\nurl = "{ollama.url}"')
        assert main(["run", "--", *UNKNOWN_FAILURE]) == 1
        (request,) = ollama.requests
    assert "hunter22" not in request["prompt"]
    assert "password=[REDACTED_PASSWORD]" in request["prompt"]
    err = capsys.readouterr().err
    assert "bytes of redacted output to local model demo" in err
    assert "[diagnosis] local model (unverified; its own confidence estimate: 62%)" in err
    assert "Suggested command (not run): frob --init" in err


def test_model_is_not_asked_when_a_rule_matches_or_it_is_off(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with serve() as ollama:
        configure(f'[llm]\nenabled = true\nmodel = "demo"\nurl = "{ollama.url}"')
        assert main(["run", "--", *MISSING_MODULE]) == 1
        assert main(["run", "--no-llm", "--", *UNKNOWN_FAILURE]) == 1
        assert main(["run", "--json", "--", *_py("print('Error: but it exits 0')")]) == 0
        assert ollama.requests == []
    assert "[llm]" not in capsys.readouterr().err


def test_unavailable_model_does_not_change_the_result(capsys: pytest.CaptureFixture[str]) -> None:
    configure('[llm]\nmodel = "demo"\nurl = "http://127.0.0.1:1"\ntimeout = 5')
    assert main(["run", "--llm", "--", *UNKNOWN_FAILURE]) == 1
    err = capsys.readouterr().err
    assert "[llm] asked local model demo: no model server" in err
    assert "no rule matched" in err


def test_llm_option_needs_a_model_name(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.run_guarded(["run", "--llm", "--", *_py("pass")]) == ExitCode.DATA_ERROR
    assert "needs a model name" in capsys.readouterr().err


def test_doctor_without_a_model(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor"]) == ExitCode.SUCCESS
    out = capsys.readouterr().out
    assert "ok    rules: 11 built-in rules" in out
    assert "off   local model" in out


def test_doctor_checks_the_model(capsys: pytest.CaptureFixture[str]) -> None:
    with serve() as ollama:
        configure(f'[llm]\nenabled = true\nmodel = "demo"\nurl = "{ollama.url}"')
        assert main(["doctor"]) == ExitCode.SUCCESS
        assert "ok    local model: demo" in capsys.readouterr().out
        ollama.models = []
        assert main(["doctor"]) == ExitCode.SUCCESS
        assert "run `ollama pull demo`" in capsys.readouterr().out
    assert main(["doctor"]) == ExitCode.SUCCESS
    assert "rules still work without it" in capsys.readouterr().out


def test_doctor_fails_on_a_broken_config(capsys: pytest.CaptureFixture[str]) -> None:
    configure("[capture")
    assert main(["doctor"]) == ExitCode.DATA_ERROR
    assert "FAIL  configuration" in capsys.readouterr().out
