"""Shared types for log parsers.

A parser looks at one cleaned line at a time and says whether it is an
important line (a finding), or context that belongs next to a finding.
The reducer does everything else, so a new parser only needs those answers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol


class Priority(IntEnum):
    """How important a line is. Lower values are kept first."""

    # The line most likely to name the root cause (fatal error, missing symbol).
    ROOT = 0
    # A specific error reported by a known tool.
    ERROR = 1
    # An error-looking line that is generic or a consequence ("make: *** Error 1").
    GENERIC_ERROR = 2
    WARNING = 3


@dataclass(frozen=True, slots=True)
class SourceLocation:
    file: str
    line: int
    column: int | None = None


@dataclass(frozen=True, slots=True)
class LineMatch:
    """What a parser found on one line."""

    priority: Priority
    # Short machine-readable label, for example "compiler_error" or "linker_error".
    kind: str
    location: SourceLocation | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    """An important line, with where it was in the original output."""

    # 1-based line number in the original text.
    line_no: int
    text: str
    priority: Priority
    kind: str
    location: SourceLocation | None = None


class Parser(Protocol):
    """Interface every format-specific parser implements."""

    name: str

    def classify(self, line: str) -> LineMatch | None:
        """Return a match if the line is important, else None."""
        ...

    def is_context_before(self, line: str) -> bool:
        """True for lines that lead up to a finding (for example include chains)."""
        ...

    def is_context_after(self, line: str) -> bool:
        """True for lines that explain the finding above them (for example source snippets)."""
        ...
