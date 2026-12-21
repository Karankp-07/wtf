"""Stable, documented exit codes for the `wtf` command (see docs/cli.md).

Values follow BSD sysexits.h where a matching meaning exists.

`wtf run -- CMD` returns the child's exit status
unchanged. These codes apply only when WTF itself fails before or instead
of running a child.
"""

from enum import IntEnum


class ExitCode(IntEnum):
    SUCCESS = 0
    # The command line could not be parsed (unknown option, missing argument).
    USAGE = 64
    # Input data (a log, a rule file, model output) is malformed.
    DATA_ERROR = 65
    # Requested input does not exist (for example, no saved diagnosis yet).
    NO_INPUT = 66
    # The subcommand is part of the CLI contract but not built yet.
    # Never reported as success.
    NOT_IMPLEMENTED = 69
    # Unexpected internal failure.
    INTERNAL = 70

    # Codes for `wtf run` when the child could not report its own status.
    # They follow the conventions of shells and GNU `timeout`.
    TIMEOUT = 124
    CANNOT_EXECUTE = 126
    COMMAND_NOT_FOUND = 127


# A child killed by signal N is reported as 128 + N, as shells do.
SIGNAL_EXIT_BASE = 128
