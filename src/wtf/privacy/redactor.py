"""Redact likely secrets from text and execution records (build guide Section 10).

WTF redacts likely secrets before inference and before anything is stored.
Detection is pattern-based: it reduces exposure but cannot guarantee that
every secret is found, and it can occasionally hide harmless text. See
docs/privacy.md for what is covered and the known gaps.

Findings record what kind of secret was found and where (label, detector,
line, length). They never contain the secret itself, so they are safe to
show, log, or store.
"""

from __future__ import annotations

import bisect
import getpass
import os
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from wtf.core.models import ExecutionRecord
from wtf.privacy import detectors
from wtf.privacy.detectors import Span


@dataclass(frozen=True, slots=True)
class RedactionConfig:
    # Layer 3: long random-looking strings.
    entropy: bool = True
    # Layer 4: home folder, project folder and username. Off by default.
    mask_paths: bool = False
    home_dir: str | None = None
    username: str | None = None
    project_dir: str | None = None

    @classmethod
    def for_current_user(
        cls, *, mask_paths: bool = False, project_dir: str | None = None
    ) -> RedactionConfig:
        """Fill in this machine's home folder and username for path masking."""
        try:
            username: str | None = getpass.getuser()
        except Exception:  # no username available (some containers)
            username = None
        return cls(
            mask_paths=mask_paths,
            home_dir=str(Path.home()),
            username=username,
            project_dir=project_dir if project_dir is not None else os.getcwd(),
        )


@dataclass(frozen=True, slots=True)
class RedactionFinding:
    """What was redacted, without the value itself."""

    label: str
    detector: str
    line: int
    length: int
    # For records: which field the finding is in, for example "stderr_text".
    field: str = ""


@dataclass(frozen=True, slots=True)
class RedactionResult:
    text: str
    findings: tuple[RedactionFinding, ...] = field(default_factory=tuple)

    def counts(self) -> dict[str, int]:
        return dict(Counter(finding.label for finding in self.findings))


def summarize(findings: Sequence[RedactionFinding]) -> str:
    """One line for the user, for example 'redacted 2 likely secrets (PASSWORD x2)'."""
    secrets = [f for f in findings if f.detector != detectors.PATH]
    paths = len(findings) - len(secrets)
    if not findings:
        return "no likely secrets found"
    parts = []
    if secrets:
        counts = Counter(f.label for f in secrets)
        detail = ", ".join(f"{label} x{count}" for label, count in sorted(counts.items()))
        noun = "secret" if len(secrets) == 1 else "secrets"
        parts.append(f"redacted {len(secrets)} likely {noun} ({detail})")
    if paths:
        parts.append(f"masked {paths} path or username occurrence{'s' if paths != 1 else ''}")
    return "; ".join(parts)


def _resolve(spans: Iterable[Span]) -> list[Span]:
    """Keep spans in the order given, dropping any that overlap one already kept."""
    starts: list[int] = []
    kept: list[Span] = []
    for span in spans:
        if span.start >= span.end:
            continue
        i = bisect.bisect_left(starts, span.start)
        if i > 0 and kept[i - 1].end > span.start:
            continue
        if i < len(kept) and kept[i].start < span.end:
            continue
        starts.insert(i, span.start)
        kept.insert(i, span)
    return kept


class Redactor:
    def __init__(self, config: RedactionConfig | None = None) -> None:
        self._config = config or RedactionConfig()

    @property
    def config(self) -> RedactionConfig:
        return self._config

    def _spans(self, text: str) -> Iterable[Span]:
        yield from detectors.known_formats(text)
        yield from detectors.context(text)
        if self._config.entropy:
            yield from detectors.high_entropy(text)
        if self._config.mask_paths:
            yield from detectors.paths(
                text,
                home_dir=self._config.home_dir,
                username=self._config.username,
                project_dir=self._config.project_dir,
            )

    def redact(self, text: str) -> RedactionResult:
        if not text:
            return RedactionResult(text)
        spans = _resolve(self._spans(text))
        if not spans:
            return RedactionResult(text)

        newlines = [m.start() for m in re.finditer("\n", text)]
        pieces: list[str] = []
        findings: list[RedactionFinding] = []
        position = 0
        for span in spans:
            pieces.append(text[position : span.start])
            pieces.append(span.replacement_text)
            position = span.end
            findings.append(
                RedactionFinding(
                    label=span.label,
                    detector=span.detector,
                    line=bisect.bisect_left(newlines, span.start) + 1,
                    length=span.end - span.start,
                )
            )
        pieces.append(text[position:])
        return RedactionResult("".join(pieces), tuple(findings))

    def redact_record(
        self, record: ExecutionRecord
    ) -> tuple[ExecutionRecord, tuple[RedactionFinding, ...]]:
        """Redact every text field of a record.

        The result is for display, inference and storage only. Its argv may no
        longer run; rerunning a command must use the original record.
        """
        findings: list[RedactionFinding] = []

        def redact_field(name: str, value: str) -> str:
            result = self.redact(value)
            findings.extend(replace(f, field=name) for f in result.findings)
            return result.text

        argv = list(record.argv)
        for i, arg in enumerate(argv):
            argv[i] = redact_field(f"argv[{i}]", arg)
            # "--password", "value" as two arguments: the second is the secret.
            if (
                i + 1 < len(argv)
                and detectors.is_secret_flag(arg)
                and not argv[i + 1].startswith("-")
            ):
                findings.append(
                    RedactionFinding(
                        label=detectors.flag_label(arg),
                        detector=detectors.CONTEXT,
                        line=1,
                        length=len(argv[i + 1]),
                        field=f"argv[{i + 1}]",
                    )
                )
                argv[i + 1] = f"[REDACTED_{detectors.flag_label(arg)}]"
        # The loop above may already have replaced later arguments; redact the rest normally.
        redacted = replace(
            record,
            command_display=redact_field("command_display", record.command_display),
            argv=tuple(argv),
            working_directory=redact_field("working_directory", record.working_directory),
            stdout_text=redact_field("stdout_text", record.stdout_text),
            stderr_text=redact_field("stderr_text", record.stderr_text),
        )
        return redacted, tuple(findings)
