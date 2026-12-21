"""What each subcommand does.

Commands connect the packages and print results. Results the user asked for go
to stdout. During `wtf run`, stdout belongs to the command being run, so WTF's
own messages go to stderr.
"""

from __future__ import annotations

import dataclasses
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from wtf import history, paths
from wtf.capture import RunOptions, RunResult, run_command
from wtf.config import Config, load_config
from wtf.core.exit_codes import SIGNAL_EXIT_BASE, ExitCode
from wtf.core.serialization import to_json
from wtf.diagnosis import load_builtin_rules
from wtf.pipeline import analyse_file, analyse_run, make_redactor
from wtf.report import Report, render, report_to_dict

_INTERRUPTED = SIGNAL_EXIT_BASE + signal.SIGINT


def _say(message: str) -> None:
    sys.stderr.write(message + "\n")


def _signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return f"signal {signum}"


def _describe_run(result: RunResult) -> list[str]:
    """What happened to the command and its output, one line per fact."""
    record = result.record
    elapsed = f"{record.duration_ms / 1000:.2f}s"
    if result.launch_error is not None:
        lines = [f"could not start command: {result.launch_error}"]
    elif result.timed_out:
        lines = [f"command timed out after {elapsed} and was terminated"]
    elif result.term_signal is not None:
        lines = [f"command was terminated by {_signal_name(result.term_signal)} after {elapsed}"]
    else:
        lines = [f"command exited with status {record.exit_code} after {elapsed}"]

    for name, truncated, total in (
        ("stdout", record.stdout_truncated, record.stdout_bytes),
        ("stderr", record.stderr_truncated, record.stderr_bytes),
    ):
        if name in result.incomplete_streams:
            lines.append(
                f"{name} was still open after the command exited (a background process may "
                "hold it); captured output may be incomplete"
            )
        elif truncated:
            lines.append(f"{name} truncated: the middle of its {total} bytes was not kept")
    return lines


def _save(report: Report, config: Config) -> None:
    if not config.save_last:
        return
    try:
        history.save_last(report, paths.state_dir())
    except OSError as exc:
        _say(f"[history] could not save this report ({exc.__class__.__name__})")


def run(
    command: Sequence[str],
    *,
    timeout: float | None,
    max_output_bytes: int | None,
    echo: bool,
    as_json: bool,
) -> int:
    # Load everything that can fail before running the command, not after.
    config = load_config(paths.config_file())
    if timeout is not None:
        config = dataclasses.replace(config, timeout=timeout)
    if max_output_bytes is not None:
        config = dataclasses.replace(config, max_output_bytes=max_output_bytes)
    rules = load_builtin_rules()
    redactor = make_redactor(config)

    stdout = getattr(sys.stderr if as_json else sys.stdout, "buffer", None)
    stderr = getattr(sys.stderr, "buffer", None)
    # Anything printed through the text layer must appear before the command's output.
    sys.stdout.flush()
    sys.stderr.flush()
    result = run_command(
        command,
        RunOptions(
            timeout=config.timeout,
            max_output_bytes=config.max_output_bytes,
            forward_signals=True,
        ),
        echo_stdout=stdout if echo else None,
        echo_stderr=stderr if echo else None,
    )
    for line in _describe_run(result):
        _say(f"[runner] {line}")

    status = result.wrapper_exit_code
    # Success needs no explanation, and neither does the user pressing Ctrl-C.
    failed = status not in (ExitCode.SUCCESS, _INTERRUPTED)
    if failed or as_json:
        report = analyse_run(result, redactor, rules)
        if not failed:
            report = dataclasses.replace(report, diagnoses=())
        else:
            _save(report, config)
        if as_json:
            print(to_json(report_to_dict(report)))
        else:
            _say(render(report))
    return status


def _show(report: Report, *, as_json: bool, verbose: bool) -> int:
    print(to_json(report_to_dict(report)) if as_json else render(report, verbose=verbose))
    return ExitCode.SUCCESS


def diagnose_file(path: Path, *, as_json: bool) -> int:
    config = load_config(paths.config_file())
    report = analyse_file(path, config, make_redactor(config), load_builtin_rules())
    _save(report, config)
    return _show(report, as_json=as_json, verbose=False)


def explain_last(*, as_json: bool) -> int:
    report = history.load_last(paths.state_dir())
    if not as_json:
        print(f"Last failure: {report.source}")
    return _show(report, as_json=as_json, verbose=True)


def show_config() -> int:
    path = paths.config_file()
    config = load_config(path)
    print(f"# {path}" + ("" if path.exists() else " (not present; using defaults)"))
    print(config.to_toml())
    return ExitCode.SUCCESS


def list_rules() -> int:
    rule_set = load_builtin_rules()
    rows = [("ID", "CATEGORY", "TITLE")]
    rows += [(rule.id, rule.category, rule.title) for rule in rule_set.rules]
    id_width = max(len(row[0]) for row in rows)
    category_width = max(len(row[1]) for row in rows)
    for rule_id, category, title in rows:
        print(f"{rule_id:<{id_width}}  {category:<{category_width}}  {title}")
    print(f"\n{len(rule_set.rules)} built-in rules (rule format version {rule_set.format_version})")
    return ExitCode.SUCCESS
