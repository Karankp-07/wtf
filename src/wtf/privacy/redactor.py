"""Redact likely secrets from text and argument lists.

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
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from wtf.core.text import split_lines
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
    def for_current_user(cls, *, entropy: bool = True) -> RedactionConfig:
        """Path masking for this machine: home folder, username and current folder."""
        try:
            username: str | None = getpass.getuser()
        except (OSError, KeyError):  # no username available, for example in some containers
            username = None
        return cls(
            entropy=entropy,
            mask_paths=True,
            home_dir=str(Path.home()),
            username=username,
            project_dir=str(Path.cwd()),
        )


@dataclass(frozen=True, slots=True)
class RedactionFinding:
    """What was redacted, without the value itself."""

    label: str
    detector: str
    line: int
    length: int
    # Where it was found: "command", or empty for the output.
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

    def redact_argv(
        self, argv: Sequence[str]
    ) -> tuple[tuple[str, ...], tuple[RedactionFinding, ...]]:
        """Redact an argument list, including a secret in the item after its flag.

        The result is for display, inference and storage only. It may no longer
        run; rerunning a command must use the original arguments.
        """
        redacted: list[str] = []
        findings: list[RedactionFinding] = []

        def replace_secret(label: str, secret: str) -> str:
            findings.append(
                RedactionFinding(label, detectors.CONTEXT, 1, len(secret), field="command")
            )
            return f"[REDACTED_{label}]"

        previous = ""
        # Set once the program is seen; it may follow another, such as sudo.
        mysql = False
        argv = list(argv)
        for i, raw in enumerate(argv):
            arg = " ".join(split_lines(raw))
            user, colon, password = arg.partition(":")
            # A value may itself start with a dash; only another long option may not.
            if detectors.is_secret_flag(previous) and not arg.startswith("--"):
                redacted.append(replace_secret(detectors.label_for_name(previous), arg))
            elif previous in ("-u", "--user") and password:
                redacted.append(user + colon + replace_secret("PASSWORD", password))
            elif argv[max(0, i - 2) : i] == ["sshpass", "-p"]:
                redacted.append(replace_secret("PASSWORD", arg))
            elif mysql and detectors.is_attached_password(arg):
                redacted.append("-p" + replace_secret("PASSWORD", arg[2:]))
            else:
                result = self.redact(arg)
                findings.extend(replace(f, field="command") for f in result.findings)
                redacted.append(result.text)
            mysql = mysql or detectors.is_mysql(raw)
            previous = raw
        return tuple(redacted), tuple(findings)
