"""Command line interface.

The CLI parses arguments and dispatches to services. It must not contain
parsing, redaction, policy, or model logic itself.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from wtf import __version__
from wtf.core.errors import WtfError
from wtf.core.exit_codes import ExitCode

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
    rules_sub.add_parser("list", help="list loaded rules")

    config = sub.add_parser("config", help="inspect configuration")
    config_sub = config.add_subparsers(dest="config_command", metavar="ACTION", required=True)
    config_sub.add_parser("show", help="show the effective configuration")

    sub.add_parser("doctor", help="check the environment WTF depends on")
    return parser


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
        return _not_implemented("run", "M2")
    if args.command == "diagnose":
        return _not_implemented("diagnose", "M6")
    if args.command == "explain":
        return _not_implemented("explain", "M6")
    if args.command == "rules":
        return _not_implemented("rules list", "M5")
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
