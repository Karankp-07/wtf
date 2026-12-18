"""Parser for Python tracebacks, warnings and pytest failure lines.

The exception line at the end of a traceback (`KeyError: 'x'`) is the root
cause. The traceback above it (header, `File ...` frames, source lines and
carets) is kept as context before it, up to the reducer's limit, so the
innermost frames survive. In chained tracebacks every exception line is a
root-cause candidate; the earliest one, the original cause, is ranked first.
"""

from __future__ import annotations

import re

from wtf.parsing.base import LineMatch, Priority, SourceLocation

_EXCEPTION_NAME = r"(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Exit|Interrupt|Fault|Failure)"

# `ModuleNotFoundError: No module named 'x'` or a bare `KeyboardInterrupt`.
_EXCEPTION = re.compile(rf"^{_EXCEPTION_NAME}(?::\s.*|:)?$")
# pytest prints failing assertions and errors as `E   AssertionError: ...`.
_PYTEST_ERROR = re.compile(rf"^E\s+{_EXCEPTION_NAME}\b")
# `app.py:3: DeprecationWarning: x` from the warnings module.
_WARNING = re.compile(r"^(?P<file>.+?):(?P<line>\d+): (?P<category>\w*Warning): ")

_CONTEXT_BEFORE = re.compile(
    r"^Traceback \(most recent call last\):$"
    r"|^\s+File \".*\", line \d+"
    r"|^\s{2,}\S"  # source lines and carets inside a traceback
    r"|^(?:During handling of the above exception, another exception occurred"
    r"|The above exception was the direct cause of the following exception):$"
)
# pytest's continuation lines after an `E   ...` line.
_CONTEXT_AFTER = re.compile(r"^E\s")


class PythonTracebackParser:
    name = "python"

    def classify(self, line: str) -> LineMatch | None:
        if _EXCEPTION.match(line):
            return LineMatch(Priority.ROOT, "python_exception")
        if _PYTEST_ERROR.match(line):
            return LineMatch(Priority.ERROR, "pytest_error")
        if m := _WARNING.match(line):
            location = SourceLocation(m.group("file"), int(m.group("line")))
            return LineMatch(Priority.WARNING, "python_warning", location)
        return None

    def is_context_before(self, line: str) -> bool:
        return bool(_CONTEXT_BEFORE.match(line))

    def is_context_after(self, line: str) -> bool:
        return bool(_CONTEXT_AFTER.match(line)) and not _PYTEST_ERROR.match(line)
