"""Analysis of a failure: redact, reduce, then diagnose.

Redaction comes first, so every later step only sees redacted text.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from wtf.capture import BoundedCapture, RunResult
from wtf.config import Config
from wtf.diagnosis import RuleSet, diagnose
from wtf.parsing import reduce_log
from wtf.privacy import RedactionConfig, RedactionFinding, Redactor
from wtf.report import Report

_READ_CHUNK_BYTES = 64 * 1024


def make_redactor(config: Config) -> Redactor:
    if not config.mask_paths:
        return Redactor(RedactionConfig(entropy=config.redact_entropy))
    return Redactor(RedactionConfig.for_current_user(entropy=config.redact_entropy))


def _analyse(
    text: str,
    *,
    source: str,
    exit_status: int | None,
    truncated: bool,
    original_bytes: int | None,
    redactor: Redactor,
    rules: RuleSet,
    earlier_redactions: Sequence[RedactionFinding] = (),
) -> Report:
    redaction = redactor.redact(text)
    context = reduce_log(
        redaction.text,
        reference=source,
        source_truncated=truncated,
        original_bytes=original_bytes,
    ).context
    return Report(
        source=source,
        exit_status=exit_status,
        context=context,
        diagnoses=diagnose(context, rules),
        redactions=(*earlier_redactions, *redaction.findings),
    )


def analyse_run(result: RunResult, redactor: Redactor, rules: RuleSet) -> Report:
    """Analyse a finished command from its stdout followed by its stderr."""
    record = result.record
    argv, command_findings = redactor.redact_argv(record.argv)
    parts = [record.stdout_text, record.stderr_text, result.launch_error or ""]
    return _analyse(
        "\n".join(part.rstrip("\n") for part in parts if part),
        source=" ".join(argv),
        exit_status=result.wrapper_exit_code,
        truncated=record.stdout_truncated or record.stderr_truncated,
        # A command that never started has only our own message as output.
        original_bytes=None if result.launch_error else record.stdout_bytes + record.stderr_bytes,
        redactor=redactor,
        rules=rules,
        earlier_redactions=command_findings,
    )


def analyse_file(path: Path, config: Config, redactor: Redactor, rules: RuleSet) -> Report:
    """Analyse a saved log. Large files are bounded the same way as captured output."""
    capture = BoundedCapture(config.max_output_bytes)
    with path.open("rb") as file:
        while chunk := file.read(_READ_CHUNK_BYTES):
            capture.add(chunk)
    return _analyse(
        capture.text(),
        source=path.name,
        exit_status=None,
        truncated=capture.truncated,
        original_bytes=capture.total_bytes,
        redactor=redactor,
        rules=rules,
    )
