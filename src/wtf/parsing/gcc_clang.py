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

from wtf.parsing.base import Priority

_DIAGNOSTIC = re.compile(
    r"^(?:[A-Za-z]:)?[^:\s][^:]*:\d+:(?:\d+:)? "
    r"(?P<severity>fatal error|error|warning|note): "
)
_DRIVER = re.compile(
    r"^(?:\S*[/\\])?(?:gcc|g\+\+|cc|c\+\+|clang|clang\+\+|cc1|cc1plus)(?:-[\d.]+)?(?:\.exe)?: "
    r"(?P<severity>fatal error|error|warning): (?P<message>.*)$"
)
_COLLECT2 = re.compile(r"^(?:\S*[/\\])?collect2(?:\.exe)?: error: ld returned \d+ exit status")
_LINKER = re.compile(
    r"^(?:\S*[/\\])?(?:ld|ld\.lld|ld\.gold|ld\.bfd|lld|ld64\.lld|mold)(?:\.exe)?: (?P<message>.*)$"
)
_LINKER_ROOT = re.compile(
    r"undefined reference to|undefined symbol|cannot find"
    r"|library (?:'[^']*' )?not found|multiple definition of",
)
_MACOS_UNDEFINED = re.compile(r"^Undefined symbols for architecture \S+:")
_MACOS_LD_SUMMARY = re.compile(r"^ld: symbol\(s\) not found for architecture")
_BUILD_TOOL = re.compile(
    r"^(?:g?make|ninja)(?:\[\d+\])?: (?:\*\*\* .*Error \d+|build stopped)"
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


class GccClangParser:
    name = "gcc_clang"

    def classify(self, line: str) -> Priority | None:
        if m := _DIAGNOSTIC.match(line):
            severity = m.group("severity")
            if severity == "note":
                return None  # notes are context for the error above them
            if severity == "fatal error":
                return Priority.ROOT
            if severity == "error":
                return Priority.ERROR
            return Priority.WARNING

        if m := _DRIVER.match(line):
            message = m.group("message")
            if message.startswith("linker command failed"):
                return Priority.GENERIC_ERROR
            if m.group("severity") == "warning":
                return Priority.WARNING
            return Priority.ROOT

        if _COLLECT2.match(line) or _MACOS_LD_SUMMARY.match(line):
            return Priority.GENERIC_ERROR

        if _MACOS_UNDEFINED.match(line):
            return Priority.ROOT

        if (m := _LINKER.match(line)) and not _CONTEXT_BEFORE.match(line):
            message = m.group("message")
            if _LINKER_ROOT.search(message):
                return Priority.ROOT
            if message.startswith("warning:"):
                return Priority.WARNING
            if message.startswith("error:"):
                return Priority.ERROR

        if "undefined reference to" in line:
            # Older binutils print "main.c:(.text+0x1e): undefined reference to `f'".
            return Priority.ROOT

        if _BUILD_TOOL.match(line):
            return Priority.GENERIC_ERROR

        return None

    def is_context_before(self, line: str) -> bool:
        return bool(_CONTEXT_BEFORE.match(line))

    def is_context_after(self, line: str) -> bool:
        if _CONTEXT_AFTER.match(line):
            return True
        m = _DIAGNOSTIC.match(line)
        return m is not None and m.group("severity") == "note"
