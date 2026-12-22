"""Command line parsing, dispatch and the top-level error policy."""

from __future__ import annotations

import argparse
import io
import math
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, TextIO

from wtf import __version__, commands
from wtf.capture import MIN_MAX_OUTPUT_BYTES, PTY_SUPPORTED
from wtf.core.errors import WtfError
from wtf.core.exit_codes import SIGNAL_EXIT_BASE, ExitCode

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
    if not 0 < number < math.inf:
        raise argparse.ArgumentTypeError("must be a finite number greater than 0")
    return number


def _output_limit(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value}") from None
    if number < MIN_MAX_OUTPUT_BYTES:
        raise argparse.ArgumentTypeError(f"must be at least {MIN_MAX_OUTPUT_BYTES}")
    return number


def _add_llm_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--llm",
        action=argparse.BooleanOptionalAction,
        help="ask the configured local model when no rule matches",
    )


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
        metavar="N",
        help="bytes kept per stream",
    )
    run.add_argument(
        "--pty",
        action="store_true",
        help="run the command in a terminal of its own, for prompts and full-screen programs",
    )
    run.add_argument("--no-echo", action="store_true", help="capture output without printing it")
    run.add_argument(
        "--json",
        action="store_true",
        help="print the report as JSON on stdout; the command's own output goes to stderr",
    )
    _add_llm_option(run)
    run.add_argument(
        "--fix",
        action="store_true",
        help="after a failure, offer to run a fix and then rerun the command",
    )
    run.add_argument(
        "--yes", action="store_true", help="with --fix, do not ask before read-only commands"
    )
    run.add_argument(
        "argv",
        nargs=argparse.REMAINDER,
        metavar="-- COMMAND [ARG ...]",
        help="command to execute; put it after `--`",
    )

    diagnose = sub.add_parser("diagnose", help="diagnose a previously captured log file")
    diagnose.add_argument("-i", "--input", required=True, type=_existing_file, help="log file")
    diagnose.add_argument("--json", action="store_true", help="print the report as JSON")
    _add_llm_option(diagnose)

    explain = sub.add_parser("explain", help="show a previous diagnosis in full")
    explain.add_argument(
        "--last", action="store_true", required=True, help="the most recent diagnosis"
    )
    explain.add_argument("--json", action="store_true", help="print the report as JSON")

    rules = sub.add_parser("rules", help="inspect diagnostic rules")
    rules_sub = rules.add_subparsers(dest="rules_command", metavar="ACTION", required=True)
    rules_sub.add_parser("list", help="list the built-in diagnostic rules")

    config = sub.add_parser("config", help="inspect configuration")
    config_sub = config.add_subparsers(dest="config_command", metavar="ACTION", required=True)
    config_sub.add_parser("show", help="show the effective configuration")

    hook = sub.add_parser("hook", help="shell integration: remember the last failed command")
    hook_sub = hook.add_subparsers(dest="hook_command", metavar="ACTION", required=True)
    hook_sub.add_parser("bash", help='print the bash hook; use it with eval "$(wtf hook bash)"')
    hook_sub.add_parser("last", help="show the last failed command the hook recorded")
    record = hook_sub.add_parser("record", help="used by the hook itself")
    record.add_argument("--status", type=int, required=True)
    record.add_argument("--started", type=int, required=True)

    sub.add_parser("doctor", help="check the environment WTF depends on")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _ParserExit as exc:
        return exc.code

    if args.command == "run":
        command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        if not command:
            sys.stderr.write("wtf run: no command given (usage: wtf run -- COMMAND [ARG ...])\n")
            return ExitCode.USAGE
        if args.pty and not PTY_SUPPORTED:
            sys.stderr.write("wtf run: --pty is not available on Windows\n")
            return ExitCode.USAGE
        return commands.run(
            command,
            timeout=args.timeout,
            max_output_bytes=args.max_output_bytes,
            llm=args.llm,
            pty=args.pty,
            echo=not args.no_echo,
            as_json=args.json,
            fix=args.fix,
            assume_yes=args.yes,
        )
    if args.command == "diagnose":
        return commands.diagnose_file(args.input, llm=args.llm, as_json=args.json)
    if args.command == "explain":
        return commands.explain_last(as_json=args.json)
    if args.command == "rules":
        return commands.list_rules()
    if args.command == "config":
        return commands.show_config()
    if args.command == "hook":
        if args.hook_command == "bash":
            return commands.print_bash_hook()
        if args.hook_command == "last":
            return commands.show_last_command()
        return commands.record_command(status=args.status, started=args.started)
    if args.command == "doctor":
        return commands.doctor()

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
    except KeyboardInterrupt:
        return SIGNAL_EXIT_BASE + signal.SIGINT
    except Exception as exc:  # a bug; report the type only, never a traceback or data
        sys.stderr.write(f"wtf: internal error: {exc.__class__.__name__}\n")
        return ExitCode.INTERNAL


def _flush_or_discard(stream: TextIO) -> None:
    """Flush a stream, or drop what is left when nobody reads it any more.

    Otherwise Python fails to flush it at exit and replaces our exit status.
    """
    try:
        stream.flush()
    except OSError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())


def entrypoint() -> None:
    # Python has no stream for a descriptor that was closed, as with `2>&-`.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    # Text may contain characters that a stream's encoding cannot represent.
    # Escaping them is better than failing and losing the command's exit status.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    status = int(run_guarded())
    for stream in (sys.stdout, sys.stderr):
        _flush_or_discard(stream)
    # A background process may still be writing, with a thread copying its output. A
    # normal exit can abort on that thread's lock and lose the status.
    # Windows statuses are unsigned; os._exit needs the same 32 bits as a signed number.
    os._exit(status - (1 << 32) if status >= 1 << 31 else status)
