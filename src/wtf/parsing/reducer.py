"""Reduce noisy output to a compact, evidence-preserving DiagnosticContext.

Steps:

1. Clean every line (colour codes and progress redraws removed).
2. Pick a format-specific parser if one recognises the output; the fallback
   parser still checks lines the specific parser does not claim.
3. Collapse noise: identical consecutive lines become one line plus a repeat
   count, and runs of 3 or more lines that differ only in numbers (progress,
   download lists) keep their first and last line. Lines that look like
   errors or warnings are never merged into a "similar lines" run.
4. Keep regions around findings, most important first, while the result fits
   the byte budget: errors first, then the last lines of output, then a few
   warnings. The most important finding is always kept.
5. Render the kept regions in their original order, with markers showing
   how many lines were left out.

The goal is evidence retention, not the smallest output: a shorter result
that loses the root-cause line is a bug.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from wtf.core.errors import ValidationError
from wtf.core.models import DiagnosticContext
from wtf.parsing.base import Finding, LineMatch, Parser, Priority
from wtf.parsing.fallback import FallbackParser
from wtf.parsing.gcc_clang import GccClangParser
from wtf.parsing.git import GitParser
from wtf.parsing.python_traceback import PythonTracebackParser
from wtf.parsing.text import cap_line, split_lines

DEFAULT_MAX_BYTES = 12 * 1024
MIN_MAX_BYTES = 2048

CONTEXT_BEFORE = 2
CONTEXT_AFTER = 2
MAX_CONTEXT_EXTENSION = 10
MAX_ERRORS_KEPT = 30
MAX_WARNINGS_WITH_ERRORS = 5
MAX_WARNINGS_WITHOUT_ERRORS = 10
MAX_EVIDENCE_LINES = 10
TAIL_LINES = 3
TAIL_LINES_WITHOUT_FINDINGS = 40
# Gaps this small are shown as the real lines; a marker would be no shorter.
SMALL_GAP_ENTRIES = 2
_SUMMARY_RESERVE_BYTES = 120

# The parser with the most matching lines wins; on a tie, the earlier one.
PARSERS: tuple[Parser, ...] = (GccClangParser(), PythonTracebackParser(), GitParser())
_FALLBACK = FallbackParser()
_DIGITS = re.compile(r"\d+")


@dataclass(frozen=True, slots=True)
class Reduction:
    context: DiagnosticContext
    # Every finding in the output, including ones left out of the reduced text.
    findings: tuple[Finding, ...] = field(default_factory=tuple)
    omitted_errors: int = 0
    omitted_warnings: int = 0


@dataclass(slots=True)
class _Entry:
    """One line of the collapsed output, or a marker standing for several lines."""

    line_no: int
    text: str
    raw_count: int = 1
    repeat: int = 1
    match: LineMatch | None = None


def _choose_parser(
    lines: Sequence[str], parsers: Sequence[Parser]
) -> tuple[Parser | None, list[LineMatch | None]]:
    """The parser matching the most lines, with its match for each line.

    The matches are returned so that lines are not classified a second time.
    """
    best: Parser | None = None
    best_matches: list[LineMatch | None] = [None] * len(lines)
    best_score = 0
    for parser in parsers:
        matches = [parser.classify(line) for line in lines]
        score = sum(match is not None for match in matches)
        if score > best_score:
            best, best_matches, best_score = parser, matches, score
    return best, best_matches


def _classify(line: str, parser: Parser | None, specific: LineMatch | None) -> LineMatch | None:
    """Final match for a line: the chosen parser's, else the fallback's."""
    if specific is not None:
        return specific
    if parser is not None and (parser.is_context_before(line) or parser.is_context_after(line)):
        return None  # the chosen parser claims this line as context
    return _FALLBACK.classify(line)


def _collapse(lines: Sequence[str], matches: Sequence[LineMatch | None]) -> list[_Entry]:
    entries: list[_Entry] = []
    i, n = 0, len(lines)
    while i < n:
        key = _DIGITS.sub("#", lines[i])
        j = i + 1
        while j < n and _DIGITS.sub("#", lines[j]) == key:
            j += 1
        run = lines[i:j]
        if all(line == run[0] for line in run):
            entries.append(_Entry(i + 1, run[0], raw_count=j - i, repeat=j - i, match=matches[i]))
        elif j - i < 3 or any(matches[k] is not None for k in range(i, j)):
            entries.extend(_Entry(k + 1, lines[k], match=matches[k]) for k in range(i, j))
        else:
            hidden = j - i - 2
            entries.append(_Entry(i + 1, lines[i]))
            entries.append(_Entry(i + 2, f"[{hidden} similar lines omitted]", raw_count=hidden))
            entries.append(_Entry(j, lines[j - 1]))
        i = j
    return entries


def _region(entries: Sequence[_Entry], index: int, parser: Parser | None) -> range:
    start = index
    if parser is not None:
        steps = 0
        while (
            start > 0
            and steps < MAX_CONTEXT_EXTENSION
            and parser.is_context_before(entries[start - 1].text)
        ):
            start -= 1
            steps += 1
    end = index
    if parser is not None:
        steps = 0
        while (
            end + 1 < len(entries)
            and steps < MAX_CONTEXT_EXTENSION
            and parser.is_context_after(entries[end + 1].text)
        ):
            end += 1
            steps += 1
    return range(max(0, start - CONTEXT_BEFORE), min(len(entries), end + CONTEXT_AFTER + 1))


def _render(entries: Sequence[_Entry], selected: set[int]) -> str:
    if not entries:
        return ""
    out: list[str] = []
    rendered_up_to = 0  # last original line number already covered
    for i in sorted(selected):
        entry = entries[i]
        gap = entry.line_no - rendered_up_to - 1
        if gap > 0:
            out.append(f"[... {gap} lines omitted ...]")
        out.append(cap_line(entry.text))
        if entry.repeat > 1 and entry.text.strip():
            out.append(f"[previous line repeated {entry.repeat - 1} more times]")
        rendered_up_to = entry.line_no + entry.raw_count - 1
    last_line = entries[-1].line_no + entries[-1].raw_count - 1
    if last_line > rendered_up_to:
        out.append(f"[... {last_line - rendered_up_to} lines omitted ...]")
    return "\n".join(out)


def _size(entries: Sequence[_Entry], selected: set[int]) -> int:
    return len(_render(entries, selected).encode("utf-8"))


def _fill_small_gaps(selected: set[int], count: int) -> set[int]:
    if not selected:
        return selected
    filled = set(selected)
    boundaries = [-1, *sorted(selected), count]
    for left, right in itertools.pairwise(boundaries):
        if 0 < right - left - 1 <= SMALL_GAP_ENTRIES:
            filled.update(range(left + 1, right))
    return filled


def reduce_log(
    text: str,
    *,
    reference: str = "input",
    max_bytes: int = DEFAULT_MAX_BYTES,
    source_truncated: bool = False,
    original_bytes: int | None = None,
) -> Reduction:
    """Reduce `text` to a DiagnosticContext that fits in about `max_bytes`.

    `source_truncated` and `original_bytes` describe the capture this text came
    from (for example a runner record whose output was cut). `truncated` in the
    result is True when the source was truncated or an error line had to be
    left out of the reduced text.
    """
    if max_bytes < MIN_MAX_BYTES:
        raise ValidationError(f"max_bytes must be at least {MIN_MAX_BYTES}")
    budget = max_bytes - _SUMMARY_RESERVE_BYTES

    lines = split_lines(text)
    parser, specific = _choose_parser(lines, PARSERS)
    matches = [_classify(line, parser, match) for line, match in zip(lines, specific, strict=True)]
    entries = _collapse(lines, matches)

    # Entry index -> its match, for every entry that is a finding.
    matched: dict[int, LineMatch] = {
        i: match for i, entry in enumerate(entries) if (match := entry.match) is not None
    }

    def rank(index: int) -> tuple[Priority, int]:
        return matched[index].priority, index

    errors = sorted((i for i, m in matched.items() if m.priority < Priority.WARNING), key=rank)
    warnings = [i for i, m in matched.items() if m.priority == Priority.WARNING]
    warning_cap = MAX_WARNINGS_WITH_ERRORS if errors else MAX_WARNINGS_WITHOUT_ERRORS

    # Candidates in the order they are offered a place in the budget.
    # None stands for "the last lines of output".
    candidates: list[int | None] = [*errors[:MAX_ERRORS_KEPT], None, *warnings[:warning_cap]]

    selected: set[int] = set()
    kept: list[int] = []
    tail_size = TAIL_LINES if matched else TAIL_LINES_WITHOUT_FINDINGS
    for candidate in candidates:
        if candidate is None:
            region = range(max(0, len(entries) - tail_size), len(entries))
            # Without findings, keep as much of the tail as fits.
            while region and _size(entries, selected | set(region)) > budget:
                region = region[1:]
            selected |= set(region)
            continue
        trial = selected | set(_region(entries, candidate, parser))
        if _size(entries, trial) <= budget:
            selected = trial
            kept.append(candidate)
        elif not kept:
            # The most important finding is always kept, without its context if need be.
            selected.add(candidate)
            kept.append(candidate)

    filled = _fill_small_gaps(selected, len(entries))
    if _size(entries, filled) <= budget:
        selected = filled

    kept_set = set(kept)
    omitted_errors = sum(1 for i in errors if i not in kept_set)
    omitted_warnings = sum(1 for i in warnings if i not in kept_set)

    reduced_text = _render(entries, selected)
    if omitted_errors or omitted_warnings:
        reduced_text += (
            f"\n[wtf: {omitted_errors} more error lines and "
            f"{omitted_warnings} more warning lines not shown]"
        )

    evidence: list[str] = []
    for index in sorted(kept, key=rank):
        line = cap_line(entries[index].text)
        if line not in evidence:
            evidence.append(line)
    evidence = evidence[:MAX_EVIDENCE_LINES]

    findings = tuple(
        Finding(
            line_no=entries[i].line_no,
            text=cap_line(entries[i].text),
            priority=match.priority,
            kind=match.kind,
            location=match.location,
        )
        for i, match in matched.items()
    )

    context = DiagnosticContext(
        original_reference=reference,
        reduced_text=reduced_text,
        evidence_lines=tuple(evidence),
        parser_name=parser.name if parser is not None else _FALLBACK.name,
        truncated=source_truncated or omitted_errors > 0,
        original_bytes=(
            original_bytes if original_bytes is not None else len(text.encode("utf-8"))
        ),
        reduced_bytes=len(reduced_text.encode("utf-8")),
    )
    return Reduction(
        context=context,
        findings=findings,
        omitted_errors=omitted_errors,
        omitted_warnings=omitted_warnings,
    )
