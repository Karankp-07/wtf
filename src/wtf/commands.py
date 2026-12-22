"""What each subcommand does.

Commands connect the packages and print results. Results the user asked for go
to stdout. During `wtf run`, stdout belongs to the command being run, so WTF's
own messages go to stderr.
"""

from __future__ import annotations

import contextlib
import dataclasses
import signal
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from wtf import history, paths
from wtf.capture import RunOptions, RunResult, run_command
from wtf.config import Config, load_config
from wtf.core.errors import ModelError, SchemaError, WtfError
from wtf.core.exit_codes import SIGNAL_EXIT_BASE, ExitCode
from wtf.core.models import CaptureMode, ExecutionRecord
from wtf.core.serialization import to_json
from wtf.core.text import clean_text
from wtf.diagnosis import load_builtin_rules
from wtf.llm import OllamaClient
from wtf.pipeline import Analyser, make_redactor, printable
from wtf.remediation import Fixer
from wtf.report import Report, fix_lines, render, report_to_dict
from wtf.safety import CommandAnalysis, analyse_text, classify

_MAX_COMMAND_CHARS = 16 * 1024
_INTERRUPTED = SIGNAL_EXIT_BASE + signal.SIGINT


def _say(message: str) -> None:
    # Losing a message, because nobody reads stderr any more, is better than
    # losing the command's exit status.
    with contextlib.suppress(OSError):
        print(clean_text(message), file=sys.stderr, flush=True)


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


def _load_config(llm: bool | None) -> Config:
    """The settings in effect, with the --llm / --no-llm choice applied."""
    config = load_config(paths.config_file())
    if llm and not config.llm_model:
        raise SchemaError("--llm", f"needs a model name: set [llm] model in {paths.config_file()}")
    return config if llm is None else dataclasses.replace(config, llm_enabled=llm)


def _save(report: Report, config: Config) -> None:
    if not config.save_last:
        return
    try:
        history.save_report(report, paths.state_dir())
    except OSError as exc:
        _say(f"[history] could not save this report ({exc.__class__.__name__})")


def run(
    command: Sequence[str],
    *,
    timeout: float | None,
    max_output_bytes: int | None,
    llm: bool | None,
    pty: bool,
    echo: bool,
    as_json: bool,
    fix: bool,
    assume_yes: bool,
) -> int:
    # Load everything that can fail before running the command, not after.
    config = _load_config(llm)
    if timeout is not None:
        config = dataclasses.replace(config, timeout=timeout)
    if max_output_bytes is not None:
        config = dataclasses.replace(config, max_output_bytes=max_output_bytes)
    analyser = Analyser(config)

    stdout = getattr(sys.stderr if as_json else sys.stdout, "buffer", None)
    stderr = getattr(sys.stderr, "buffer", None)
    options = RunOptions(
        timeout=config.timeout,
        max_output_bytes=config.max_output_bytes,
        forward_signals=True,
        pty=pty,
    )

    def execute(argv: Sequence[str], options: RunOptions = options) -> RunResult:
        # Anything printed through the text layer must appear before the command's output.
        sys.stdout.flush()
        sys.stderr.flush()
        result = run_command(
            argv,
            options,
            echo_stdout=stdout if echo else None,
            echo_stderr=stderr if echo else None,
        )
        for line in _describe_run(result):
            _say(printable(f"[runner] {line}", analyser.redactor))
        return result

    result = execute(command)
    status = result.wrapper_exit_code
    # Success needs no explanation, and neither does the user pressing Ctrl-C.
    failed = status not in (ExitCode.SUCCESS, _INTERRUPTED)
    if not failed and not as_json:
        return status

    try:
        report = analyser.analyse_run(result)
        if not as_json:
            _say(render(report))
        if failed:
            _save(report, config)
        if failed and fix and (chosen := _choose_fix(report)) is not None:
            fixer = Fixer(
                # Without a terminal: git would start the pager a repository names.
                run=lambda argv: execute(argv, dataclasses.replace(options, pty=False)),
                rerun=execute,
                say=_say,
                confirm=lambda question: _ask(question).lower() in ("y", "yes"),
                redactor=analyser.redactor,
                assume_yes=assume_yes,
            )
            attempt, rerun = fixer.attempt(chosen, command)
            if rerun is not None:
                status = rerun.wrapper_exit_code
            report = dataclasses.replace(report, fix=attempt)
            _save(report, config)
            if not as_json:
                _say("\n".join(fix_lines(attempt)))
        if as_json:
            print(to_json(report_to_dict(report)))
    except KeyboardInterrupt:
        _say("[wtf] interrupted")
    except Exception as exc:
        # The command has already run. A bug here must not hide how it ended.
        _say(f"[wtf] could not finish the report ({exc.__class__.__name__})")
    return status


def _ask(question: str) -> str:
    """One line from the user. End of input counts as an empty answer."""
    print(question, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip() if sys.stdin else ""


def _choose_fix(report: Report) -> CommandAnalysis | None:
    """The command to try: the best rule's, or one the user types instead.

    A command from a model is shown in the report but never offered here.
    """
    remediation = report.diagnoses[0].remediation if report.diagnoses else None
    suggested = remediation.argv if remediation is not None else ()
    if suggested:
        prompt = f"[fix] Enter to try `{' '.join(suggested)}`, or type a command, or `skip`: "
    else:
        prompt = "[fix] Type a command to try, or Enter to skip: "
    answer = _ask(prompt)
    if answer == "skip" or not (answer or suggested):
        return None
    return analyse_text(answer) if answer else classify(suggested)


def _show(report: Report, *, as_json: bool, verbose: bool) -> int:
    if as_json:
        print(to_json(report_to_dict(report)))
    else:
        print(clean_text(render(report, verbose=verbose)))
    return ExitCode.SUCCESS


def diagnose_file(path: Path, *, llm: bool | None, as_json: bool) -> int:
    config = _load_config(llm)
    report = Analyser(config).analyse_file(path)
    _save(report, config)
    return _show(report, as_json=as_json, verbose=False)


def explain_last(*, as_json: bool) -> int:
    report = history.load_report(paths.state_dir())
    if not as_json:
        print(clean_text(f"Last failure: {report.source}"))
    return _show(report, as_json=as_json, verbose=True)


def print_bash_hook() -> int:
    script = resources.files("wtf").joinpath("hook.bash").read_bytes()
    # As bytes: on Windows, text mode would add carriage returns that bash rejects.
    sys.stdout.buffer.write(script)
    return ExitCode.SUCCESS


def record_command(*, status: int, started: int) -> int:
    """Called by the shell hook, with the failed command line on stdin."""
    config = load_config(paths.config_file())
    command = sys.stdin.read(_MAX_COMMAND_CHARS).strip()
    if not config.save_last or not command or command.split()[0] == "wtf":
        return ExitCode.SUCCESS
    redactor = make_redactor(config)
    now = datetime.now(timezone.utc)
    started_at = min(datetime.fromtimestamp(started, timezone.utc), now)
    record = ExecutionRecord(
        command_display=printable(command, redactor),
        argv=(),  # only the shell knows how it splits this command
        working_directory=printable(str(Path.cwd()), redactor),
        shell_name="bash",
        started_at=started_at,
        duration_ms=int((now - started_at).total_seconds()) * 1000,
        exit_code=status,
        capture_mode=CaptureMode.SHELL_METADATA,
    )
    history.save_command(record, paths.state_dir())
    return ExitCode.SUCCESS


def show_last_command() -> int:
    record = history.load_command(paths.state_dir())
    started = record.started_at.astimezone()
    print(f"Command:  {clean_text(record.command_display)}")
    print(f"Status:   {record.exit_code}")
    print(f"Folder:   {clean_text(record.working_directory)}")
    print(f"Started:  {started:%Y-%m-%d %H:%M:%S}, took about {record.duration_ms // 1000}s")
    print("Its output was not recorded. To diagnose it, run it again with `wtf run -- COMMAND`.")
    return ExitCode.SUCCESS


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


def doctor() -> int:
    """Check what WTF depends on. Only problems that stop it from working are failures."""
    failed = False

    def report(status: str, name: str, detail: str) -> None:
        print(f"{status:<5} {name}: {detail}")

    report("ok", "python", ".".join(map(str, sys.version_info[:3])))

    config = Config()
    path = paths.config_file()
    try:
        config = load_config(path)
        report("ok", "configuration", str(path) if path.exists() else "using defaults")
    except WtfError as exc:
        failed = True
        report("FAIL", "configuration", str(exc))

    try:
        report("ok", "rules", f"{len(load_builtin_rules().rules)} built-in rules")
    except WtfError as exc:
        failed = True
        report("FAIL", "rules", str(exc))

    if not config.llm_enabled:
        report("off", "local model", "optional; enable it in the [llm] settings")
    else:
        client = OllamaClient(config.llm_url, config.llm_model, config.llm_timeout)
        try:
            if client.is_installed():
                report("ok", "local model", f"{client.name} at {config.llm_url}")
            else:
                report("warn", "local model", f"not installed; run `ollama pull {client.name}`")
        except ModelError as exc:
            report("warn", "local model", f"{exc}; rules still work without it")
    return ExitCode.DATA_ERROR if failed else ExitCode.SUCCESS
