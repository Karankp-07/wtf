"""Stable, documented exit codes for the `wtf` command (see docs/cli.md).

Values follow BSD sysexits.h where a matching meaning exists.

From milestone M2 on, `wtf run -- CMD` returns the child's exit status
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
    # The subcommand is part of the CLI contract but not built yet.
    # Never reported as success.
    NOT_IMPLEMENTED = 69
    # Unexpected internal failure.
    INTERNAL = 70
