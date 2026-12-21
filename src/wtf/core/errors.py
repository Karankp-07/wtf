"""Error types and the project's error-handling policy.

Policy (see docs/architecture.md):

* Expected failures raise a subclass of WtfError. Each carries the exit code
  the CLI should return, so the CLI never has to guess.
* Any other exception is a bug. The CLI reports it as an internal error
  (exit 70) without a traceback.
* Error messages must never contain secret values or raw command output.
  Describe what failed (a field name, a file path), not the data itself.
"""

from __future__ import annotations

from wtf.core.exit_codes import ExitCode


class WtfError(Exception):
    """Base class for all expected WTF failures."""

    exit_code: ExitCode = ExitCode.INTERNAL


class ValidationError(WtfError, ValueError):
    """A value broke an invariant of a core type (for example a negative duration)."""


class MissingInputError(WtfError):
    """Something the user asked for does not exist."""

    exit_code = ExitCode.NO_INPUT


class ModelError(WtfError):
    """The local model is unavailable or gave no usable answer."""


class SchemaError(WtfError, ValueError):
    """Serialized data (JSON, rules, model output) does not match the expected schema.

    `path` points at the offending field, for example `diagnosis.remediation.risk`.
    """

    exit_code = ExitCode.DATA_ERROR

    def __init__(self, path: str, problem: str) -> None:
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem
