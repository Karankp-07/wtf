"""Parser for GCC and Clang compiler and linker output.

Recognised:

* diagnostics such as `src/a.c:12:5: error: message` (with or without a
  column, Windows drive letters allowed),
* driver messages such as `gcc: fatal error: no input files`,
* linker errors from GNU ld, gold, lld and the macOS linker,
* build tool summaries such as `make: *** [...] Error 1`, ranked low because
  they report a failure rather than its cause.

Include chains ("In file included from ...") are kept before an error, and
source snippets, carets and notes are kept after it.
"""

from __future__ import annotations

import re

from wtf.parsing.base import LineMatch, Priority, SourceLocation

_DIAGNOSTIC = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)? "
    r"(?P<severity>fatal error|error|warning|note): (?P<message>.*)$"
)
_DRIVER = re.compile(
    r"^(?:\S*[/\\])?(?:gcc|g\+\+|cc|c\+\+|clang|clang\+\+|cc1|cc1plus)(?:-[\d.]+)?(?:\.exe)?: "
    r"(?P<severity>fatal error|error|warning): (?P<message>.*)$"
)
_COLLECT2 = re.compile(r"^(?:\S*[/\\])?collect2(?:\.exe)?: error: ld returned \d+ exit status")
_LINKER = re.compile(
    r"^(?:\S*[/\\])?(?:ld|ld\.lld|ld\.gold|ld\.bfd|lld|ld64\.lld)(?:\.exe)?: (?P<message>.*)$"
)
_LINKER_ROOT = re.compile(
    r"undefined reference to|undefined symbol|cannot find -l|cannot find|multiple definition of",
)
_MACOS_UNDEFINED = re.compile(r"^Undefined symbols for architecture \S+:")
_MACOS_LD_SUMMARY = re.compile(r"^ld: symbol\(s\) not found for architecture")
_BUILD_TOOL = re.compile(
    r"^(?:g?make|gmake|ninja)(?:\[\d+\])?: (?:\*\*\* .*Error \d+|build stopped)"
    r"|^FAILED: "
)

_CONTEXT_BEFORE = re.compile(
    r"^In file included from .*[:,]$"
    r"|^\s+from .*[:,]$"
    r"|^.*: In (?:member |static )?function [\u2018'`].*[\u2019'`]:$"
    r"|^.*: In instantiation of "
    r"|^.*: At (?:global scope|top level):$"
    r"|^(?:\S*[/\\])?ld(?:\.\w+)?: .*: in function [\u2018'`].*[\u2019'`]:$"
)
_CONTEXT_AFTER = re.compile(
    r"^\s*\d*\s*\|"  # source snippet: "   12 |   foo();" and the caret line "      |   ^~~"
    r"|^\s+\^[~\s]*$"  # older caret style
    r"|^>>> "  # lld: ">>> referenced by main.c"
    r"|^compilation terminated\.$"
    r"|^\d+ (?:warnings?|errors?)(?: and \d+ (?:warnings?|errors?))? generated\.$"
)


def _location(match: re.Match[str]) -> SourceLocation:
    column = match.group("col")
    return SourceLocation(
        file=match.group("file"),
        line=int(match.group("line")),
        column=int(column) if column else None,
    )


class GccClangParser:
    name = "gcc_clang"

    def classify(self, line: str) -> LineMatch | None:
        if m := _DIAGNOSTIC.match(line):
            severity = m.group("severity")
            if severity == "note":
                return None  # notes are context for the error above them
            if severity == "fatal error":
                return LineMatch(Priority.ROOT, "compiler_fatal_error", _location(m))
            if severity == "error":
                return LineMatch(Priority.ERROR, "compiler_error", _location(m))
            return LineMatch(Priority.WARNING, "compiler_warning", _location(m))

        if m := _DRIVER.match(line):
            message = m.group("message")
            if message.startswith("linker command failed"):
                return LineMatch(Priority.GENERIC_ERROR, "linker_failed")
            if m.group("severity") == "warning":
                return LineMatch(Priority.WARNING, "compiler_warning")
            return LineMatch(Priority.ROOT, "compiler_driver_error")

        if _COLLECT2.match(line) or _MACOS_LD_SUMMARY.match(line):
            return LineMatch(Priority.GENERIC_ERROR, "linker_failed")

        if _MACOS_UNDEFINED.match(line):
            return LineMatch(Priority.ROOT, "linker_error")

        if (m := _LINKER.match(line)) and not _CONTEXT_BEFORE.match(line):
            message = m.group("message")
            if _LINKER_ROOT.search(message):
                return LineMatch(Priority.ROOT, "linker_error")
            if message.startswith("warning:"):
                return LineMatch(Priority.WARNING, "linker_warning")
            if message.startswith("error:"):
                return LineMatch(Priority.ERROR, "linker_error")

        if _LINKER_ROOT.search(line) and "undefined reference to" in line:
            # Older binutils print "main.c:(.text+0x1e): undefined reference to `f'".
            return LineMatch(Priority.ROOT, "linker_error")

        if _BUILD_TOOL.match(line):
            return LineMatch(Priority.GENERIC_ERROR, "build_tool_failed")

        return None

    def is_context_before(self, line: str) -> bool:
        return bool(_CONTEXT_BEFORE.match(line))

    def is_context_after(self, line: str) -> bool:
        if _CONTEXT_AFTER.match(line):
            return True
        m = _DIAGNOSTIC.match(line)
        return m is not None and m.group("severity") == "note"
