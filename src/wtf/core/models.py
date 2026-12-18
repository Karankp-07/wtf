"""Core data contracts (build guide, Section 7).

Every module passes these typed objects to the next one instead of loose
dicts or strings. All classes are frozen: once created, a record cannot be
changed, and its invariants are checked in __post_init__.

Privacy note: ExecutionRecord holds raw command output, which may contain
secrets. Nothing here redacts it. Redaction (M4) must run before any of this
data is sent to a model or written to disk.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from wtf.core.errors import ValidationError


class CaptureMode(str, Enum):
    """How a command's output was captured."""

    SUBPROCESS = "subprocess"
    PTY = "pty"
    SHELL_METADATA = "shell_metadata"


class DiagnosisSource(str, Enum):
    """Who produced a diagnosis."""

    RULE = "rule"
    LOCAL_LLM = "local_llm"


class RiskLevel(str, Enum):
    """Risk of running a remediation command (Section 13)."""

    READ_ONLY = "read_only"
    MODIFIES_FILES = "modifies_files"
    HIGH_RISK = "high_risk"
    UNKNOWN = "unknown"


class VerificationStatus(str, Enum):
    """Outcome of checking whether the original failure is fixed (Section 14)."""

    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    NOT_RUN = "not_run"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


@dataclass(frozen=True, slots=True)
class ExecutionRecord:
    """Everything known about one command execution."""

    # For display only. Never execute this string; use argv.
    command_display: str
    # The exact argument vector, when the command was run directly.
    argv: tuple[str, ...]
    working_directory: str
    started_at: datetime
    duration_ms: int = 0
    # None when the process did not exit normally (killed, timed out, not started).
    exit_code: int | None = None
    shell_name: str = ""
    stdout_text: str = ""
    stderr_text: str = ""
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    # Total bytes the command wrote, including any that were not kept.
    stdout_bytes: int = 0
    stderr_bytes: int = 0
    capture_mode: CaptureMode = CaptureMode.SUBPROCESS

    def __post_init__(self) -> None:
        _require(
            self.started_at.tzinfo is not None,
            "ExecutionRecord.started_at must be timezone-aware",
        )
        _require(self.duration_ms >= 0, "ExecutionRecord.duration_ms must not be negative")
        _require(
            self.stdout_bytes >= 0 and self.stderr_bytes >= 0,
            "ExecutionRecord byte counts must not be negative",
        )

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0


@dataclass(frozen=True, slots=True)
class DiagnosticContext:
    """Reduced, evidence-preserving view of captured output (Section 9)."""

    # An in-memory or session reference. Never a path to a raw secret-bearing log.
    original_reference: str
    reduced_text: str
    evidence_lines: tuple[str, ...]
    parser_name: str
    truncated: bool = False
    original_bytes: int = 0
    reduced_bytes: int = 0

    def __post_init__(self) -> None:
        _require(self.original_bytes >= 0, "DiagnosticContext.original_bytes must not be negative")
        _require(self.reduced_bytes >= 0, "DiagnosticContext.reduced_bytes must not be negative")
        _require(bool(self.parser_name), "DiagnosticContext.parser_name must not be empty")

    @property
    def reduction_ratio(self) -> float:
        """1 - reduced/original, as defined in Section 16. 0.0 for empty input."""
        if self.original_bytes == 0:
            return 0.0
        return 1.0 - self.reduced_bytes / self.original_bytes


@dataclass(frozen=True, slots=True)
class Remediation:
    """A proposed fix. Proposing is not executing: see M8 and M9."""

    explanation: str
    argv: tuple[str, ...] = ()
    display_command: str = ""
    risk: RiskLevel = RiskLevel.UNKNOWN
    requires_approval: bool = True
    verification_description: str = ""

    def __post_init__(self) -> None:
        # Fail closed: anything not known to be safe always needs approval.
        _require(
            self.requires_approval or self.risk is RiskLevel.READ_ONLY,
            f"Remediation with risk '{self.risk.value}' must require approval",
        )


@dataclass(frozen=True, slots=True)
class Diagnosis:
    """The explanation of a failure, with the evidence that supports it."""

    category: str
    root_cause: str
    evidence: tuple[str, ...]
    source: DiagnosisSource = DiagnosisSource.RULE
    rule_id: str | None = None
    # An estimate, not a calibrated probability. Always shown as such.
    confidence_estimate: float | None = None
    remediation: Remediation | None = None
    limitations: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        _require(bool(self.category), "Diagnosis.category must not be empty")
        _require(bool(self.root_cause), "Diagnosis.root_cause must not be empty")
        if self.source is DiagnosisSource.RULE:
            _require(self.rule_id is not None, "a rule Diagnosis must have a rule_id")
        if self.confidence_estimate is not None:
            _require(
                math.isfinite(self.confidence_estimate) and 0.0 <= self.confidence_estimate <= 1.0,
                "Diagnosis.confidence_estimate must be between 0 and 1",
            )
