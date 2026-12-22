"""Conservative parser for output in an unknown format.

It flags lines with error or warning words. It is a heuristic: it can miss
errors phrased in unusual ways and can flag harmless lines. Phrases that
report zero problems ("0 errors", "failed: 0") and command line flags such
as `-Werror` are ignored.
"""

from __future__ import annotations

import re

from wtf.parsing.base import LineMatch, Priority

# Parts of a line that look like problems but are not.
_NOT_A_PROBLEM = re.compile(
    r"\b(?:0|no|zero|without) (?:errors?|failures?|failed|warnings?)\b"
    r"|\b(?:errors?|failures?|failed|warnings?)\s*[:=]\s*0\b"
    r"|(?<!\S)--?[\w-]*(?:error|fail|warn)[\w=,-]*",
    re.IGNORECASE,
)

_ERROR = re.compile(
    r"\b(?:errors?|fatal|failed|failure|exception|panic|panicked|segmentation fault"
    r"|aborted|denied|unable to|cannot|can't|could not|couldn't|not found"
    r"|not recognized|no matching|no module named|non-zero code"
    r"|unresolved|unsatisfiable|expired|port \d+ (?:is|was) (?:already )?in use"
    r"|unknown (?:command|directive|option)"
    r"|no such file or directory|address already in use|rejected|refused)\b"
    r"|: undefined: |^\s+expect\(received\)|npm ERR!|^E: |^Traceback \(most recent call last\)",
    re.IGNORECASE,
)

# Exception class names such as ModuleNotFoundError. Case-sensitive on purpose.
_EXCEPTION_NAME = re.compile(r"\b[A-Z]\w*(?:Error|Exception)\b")

_WARNING = re.compile(r"\bwarn(?:ing|ings)?\b|^W: |npm WARN", re.IGNORECASE)

# A tool prefix with nothing after it ("npm ERR!") says nothing by itself.
_BARE_PREFIX = re.compile(r"^\s*(?:npm (?:ERR!|WARN)|E:|W:)\s*$")


class FallbackParser:
    name = "fallback"

    def classify(self, line: str) -> LineMatch | None:
        if _BARE_PREFIX.match(line):
            return None
        relevant = _NOT_A_PROBLEM.sub(" ", line)
        if _ERROR.search(relevant) or _EXCEPTION_NAME.search(relevant):
            return LineMatch(Priority.GENERIC_ERROR, "generic_error")
        if _WARNING.search(relevant):
            return LineMatch(Priority.WARNING, "generic_warning")
        return None

    def is_context_before(self, line: str) -> bool:
        return False

    def is_context_after(self, line: str) -> bool:
        return False
