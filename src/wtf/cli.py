"""Command line interface.

The CLI parses arguments and dispatches to services. It must not contain
parsing, redaction, policy, or model logic itself.
"""

from __future__ import annotations

import argparse
import signal
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from wtf import __version__
from wtf.capture import (
    DEFAULT_MAX_OUTPUT_BYTES,
    MIN_MAX_OUTPUT_BYTES,
    RunOptions,
    RunResult,
    run_command,
)
from wtf.core.errors import WtfError
from wtf.core.exit_codes import ExitCode
from wtf.diagnosis import load_builtin_rules

DESCRIPTION = (
    "WTF: a local-first terminal diagnostic and remediation engine.\n"
    "Diagnose with evidence. Remediate with control. Verify before declaring success."
)


class _ParserExit(Exception):
    """Raised instead of sys.exit so main() always returns an exit code."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that reports usage errors with our exit code and never exits."""

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            sys.stderr.write(message)
        raise _ParserExit(ExitCode.SUCCESS if status == 0 else ExitCode.USAGE)

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {message}\n")
        raise _ParserExit(ExitCode.USAGE)


def _existing_file(value: str) -> Path:
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"file not found: {value}")
    return path


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {value}") from None
    if not number > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


def _output_limit(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value}") from None
    if number < MIN_MAX_OUTPUT_BYTES:
        raise argparse.ArgumentTypeError(f"must be at least {MIN_MAX_OUTPUT_BYTES}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="wtf",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"wtf {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    run = sub.add_parser("run", help="run a command, capture its output, diagnose a failure")
    run.add_argument(
        "--timeout",
        type=_positive_float,
        metavar="SECONDS",
        help="terminate the command after this",
    )
    run.add_argument(
        "--max-output-bytes",
        type=_output_limit,
        default=DEFAULT_MAX_OUTPUT_BYTES,
        metavar="N",
        help=f"bytes kept per stream (default {DEFAULT_MAX_OUTPUT_BYTES})",
    )
    run.add_argument("--no-echo", action="store_true", help="capture output without printing it")
    run.add_argument(
        "argv",
        nargs=argparse.REMAINDER,
        metavar="-- COMMAND [ARG ...]",
        help="command to execute; put it after `--`",
    )

    diagnose = sub.add_parser("diagnose", help="diagnose a previously captured log file")
    diagnose.add_argument("-i", "--input", required=True, type=_existing_file, help="log file")

    explain = sub.add_parser("explain", help="explain a previous diagnosis")
    explain.add_argument("--last", action="store_true", help="explain the most recent diagnosis")

    rules = sub.add_parser("rules", help="inspect diagnostic rules")
    rules_sub = rules.add_subparsers(dest="rules_command", metavar="ACTION", required=True)
    rules_sub.add_parser("list", help="list the built-in diagnostic rules")

    config = sub.add_parser("config", help="inspect configuration")
    config_sub = config.add_subparsers(dest="config_command", metavar="ACTION", required=True)
    config_sub.add_parser("show", help="show the effective configuration")

    sub.add_parser("doctor", help="check the environment WTF depends on")
    return parser


def _format_seconds(ms: int) -> str:
    return f"{ms / 1000:.2f}s"


def _signal_name(signum: int) -> str:
    try:
        return signal.Signals(signum).name
    except ValueError:
        return f"signal {signum}"


def _report_run(result: RunResult) -> None:
    """Tell the user, on stderr, exactly what happened to the command and its output."""
    record = result.record
    lines: list[str] = []
    elapsed = _format_seconds(record.duration_ms)
    if result.launch_error is not None:
        lines.append(f"could not start command: {result.launch_error}")
    elif result.timed_out:
        lines.append(f"command timed out after {elapsed} and was terminated")
    elif result.term_signal is not None:
        name = _signal_name(result.term_signal)
        lines.append(f"command was terminated by {name} after {elapsed}")
    else:
        lines.append(f"command exited with status {record.exit_code} after {elapsed}")

    for name, truncated, total, text in (
        ("stdout", record.stdout_truncated, record.stdout_bytes, record.stdout_text),
        ("stderr", record.stderr_truncated, record.stderr_bytes, record.stderr_text),
    ):
        if name in result.incomplete_streams:
            lines.append(
                f"{name} was still open after the command exited (a background process may "
                "hold it); captured output may be incomplete"
            )
        elif truncated:
            kept = len(text.encode("utf-8", errors="replace"))
            lines.append(f"{name} truncated: kept about {kept} of {total} bytes")

    if result.wrapper_exit_code != ExitCode.SUCCESS and result.launch_error is None:
        lines.append("diagnosis is not available yet (planned for milestone M6)")
    for line in lines:
        sys.stderr.write(f"[runner] {line}\n")


def _run(args: argparse.Namespace, command: list[str]) -> int:
    options = RunOptions(
        timeout=args.timeout,
        max_output_bytes=args.max_output_bytes,
        forward_signals=True,
    )
    echo_out = None if args.no_echo else getattr(sys.stdout, "buffer", None)
    echo_err = None if args.no_echo else getattr(sys.stderr, "buffer", None)
    # Anything we printed through the text layer must appear before the child's output.
    sys.stdout.flush()
    sys.stderr.flush()
    result = run_command(command, options, echo_stdout=echo_out, echo_stderr=echo_err)
    _report_run(result)
    return result.wrapper_exit_code


def _rules_list() -> int:
    rule_set = load_builtin_rules()
    id_width = max(len("ID"), *(len(rule.id) for rule in rule_set.rules))
    category_width = max(len("CATEGORY"), *(len(rule.category) for rule in rule_set.rules))
    print(f"{'ID':<{id_width}}  {'CATEGORY':<{category_width}}  TITLE")
    for rule in rule_set.rules:
        print(f"{rule.id:<{id_width}}  {rule.category:<{category_width}}  {rule.title}")
    print(f"\n{len(rule_set.rules)} built-in rules (rule format version {rule_set.format_version})")
    return ExitCode.SUCCESS


def _not_implemented(command: str, milestone: str) -> int:
    sys.stderr.write(f"wtf {command}: not implemented yet, planned for milestone {milestone}.\n")
    return ExitCode.NOT_IMPLEMENTED


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _ParserExit as exc:
        return exc.code

    if args.command == "run":
        command = list(args.argv)
        if command[:1] == ["--"]:
            command = command[1:]
        if not command:
            sys.stderr.write("wtf run: no command given (usage: wtf run -- COMMAND [ARG ...])\n")
            return ExitCode.USAGE
        return _run(args, command)
    if args.command == "diagnose":
        return _not_implemented("diagnose", "M6")
    if args.command == "explain":
        return _not_implemented("explain", "M6")
    if args.command == "rules":
        return _rules_list()
    if args.command == "config":
        return _not_implemented("config show", "M6")
    if args.command == "doctor":
        return _not_implemented("doctor", "M7")

    # No subcommand: show help and report a usage error.
    parser.print_help(sys.stderr)
    return ExitCode.USAGE


def run_guarded(argv: Sequence[str] | None = None) -> int:
    """Run main() and apply the error policy in wtf.core.errors."""
    try:
        return main(argv)
    except WtfError as exc:
        # Expected failure: its message is written to be safe to show.
        sys.stderr.write(f"wtf: error: {exc}\n")
        return exc.exit_code
    except Exception as exc:  # a bug; report the type only, never a traceback or data
        sys.stderr.write(f"wtf: internal error: {exc.__class__.__name__}\n")
        return ExitCode.INTERNAL


def entrypoint() -> None:
    sys.exit(int(run_guarded()))
