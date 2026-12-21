"""Deterministic rule matching.

Rules run on a DiagnosticContext: the reduced, redacted output. Each rule that
matches produces a Diagnosis whose evidence is the exact lines it matched.

When several rules match, the best one comes first:

1. Evidence strength: the rule whose matched lines rank highest among the
   parser's evidence lines wins. The parser puts the most likely root cause
   first, so a rule matching "No matching distribution found" beats one
   matching the Docker step that failed because of it.
2. Specificity: then the rule with more of its patterns matched.
3. File order breaks any remaining tie.

No match returns an empty tuple; the caller decides what to do next (for
example, ask a local model).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from wtf.core.models import Diagnosis, DiagnosisSource, DiagnosticContext, Remediation
from wtf.diagnosis.rules import Rule, RuleSet

MAX_EVIDENCE_LINES = 5
# Extracted values are shown to the user; keep them short.
MAX_VALUE_CHARS = 120


@dataclass(frozen=True, slots=True)
class _Match:
    rule: Rule
    # Indexes of the matched lines, strongest evidence first.
    line_indexes: tuple[int, ...]
    patterns_matched: int


def _lines_matching(pattern: re.Pattern[str], lines: list[str]) -> list[int]:
    return [i for i, line in enumerate(lines) if pattern.search(line)]


def _match(rule: Rule, lines: list[str], strength: list[int]) -> _Match | None:
    if any(_lines_matching(pattern, lines) for pattern in rule.match_none):
        return None
    matched: set[int] = set()
    patterns_matched = 0
    for pattern in rule.match_all:
        found = _lines_matching(pattern, lines)
        if not found:
            return None
        matched.update(found)
        patterns_matched += 1
    any_found = False
    for pattern in rule.match_any:
        found = _lines_matching(pattern, lines)
        if found:
            any_found = True
            matched.update(found)
            patterns_matched += 1
    if rule.match_any and not any_found:
        return None
    ordered = sorted(matched, key=lambda i: (strength[i], i))
    return _Match(rule, tuple(ordered), patterns_matched)


def _extract(rule: Rule, matched_lines: list[str], all_lines: list[str]) -> dict[str, str]:
    """Values for the rule's templates.

    Only the lines the rule matched are searched, unless the extractor opts in to
    the rest of the output. A loose pattern such as `port 22` would otherwise
    pick up values from unrelated lines.
    """
    values: dict[str, str] = {}
    for extractor in rule.extractors:
        search_lines = [*matched_lines, *all_lines] if extractor.anywhere else matched_lines
        found = next(
            (
                value
                for line in search_lines
                for pattern in extractor.patterns
                # The group is None when an optional part of the pattern did not match.
                if (m := pattern.search(line))
                and (value := (m.group(extractor.name) or "").strip())
            ),
            None,
        )
        values[extractor.name] = found[:MAX_VALUE_CHARS] if found else extractor.default
    return values


def _diagnosis(match: _Match, lines: list[str]) -> Diagnosis:
    rule = match.rule
    matched_lines = [lines[i] for i in match.line_indexes]
    values = _extract(rule, matched_lines, lines)
    evidence = tuple(dict.fromkeys(matched_lines))[:MAX_EVIDENCE_LINES]
    return Diagnosis(
        category=rule.category,
        root_cause=rule.root_cause.format_map(values),
        evidence=evidence,
        source=DiagnosisSource.RULE,
        rule_id=rule.id,
        # The risk stays unknown here; judging commands is the safety package's job.
        remediation=Remediation(
            explanation=rule.next_step.format_map(values),
            argv=rule.command,
            display_command=" ".join(rule.command),
            verification_description=rule.verification.format_map(values),
        ),
        limitations=rule.limitations,
    )


def diagnose(context: DiagnosticContext, rules: RuleSet) -> tuple[Diagnosis, ...]:
    """Every matching rule's diagnosis, best first. Empty when nothing matches."""
    lines = context.reduced_text.splitlines()
    evidence_rank: dict[str, int] = {}
    for rank, line in enumerate(context.evidence_lines):
        evidence_rank.setdefault(line, rank)
    # Per line: its rank in the parser's evidence; lower is stronger.
    strength = [evidence_rank.get(line, len(context.evidence_lines)) for line in lines]

    ranked: list[tuple[tuple[int, int, int], _Match]] = []
    for position, rule in enumerate(rules.rules):
        match = _match(rule, lines, strength)
        if match is not None:
            best = strength[match.line_indexes[0]]
            ranked.append(((best, -match.patterns_matched, position), match))
    ranked.sort(key=lambda item: item[0])
    return tuple(_diagnosis(match, lines) for _, match in ranked)
