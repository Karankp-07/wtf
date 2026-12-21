"""The result of analysing a failure, and how it is shown and stored.

A Report holds only redacted text, so it is safe to print, save, or pass to a
model.
"""

from __future__ import annotations

from dataclasses import dataclass

from wtf.core.errors import SchemaError
from wtf.core.models import Diagnosis, DiagnosisSource, DiagnosticContext
from wtf.core.schema import ObjectReader
from wtf.core.serialization import (
    JsonDict,
    diagnosis_from_dict,
    diagnosis_to_dict,
    diagnostic_context_from_dict,
    diagnostic_context_to_dict,
)
from wtf.privacy import RedactionFinding, summarize
from wtf.remediation import FixAttempt, fix_attempt_from_dict, fix_attempt_to_dict

REPORT_VERSION = 1


@dataclass(frozen=True, slots=True)
class Report:
    # The redacted command line, or the name of the analysed file.
    source: str
    # Exit status of the command. None when a file was analysed.
    exit_status: int | None
    context: DiagnosticContext
    # Best first. Empty when nothing explains the failure.
    diagnoses: tuple[Diagnosis, ...]
    redactions: tuple[RedactionFinding, ...]
    # What was sent to a local model, or why it gave no answer. Empty when none was asked.
    model_note: str = ""
    # The fix tried with --fix, if any.
    fix: FixAttempt | None = None


def report_to_dict(report: Report) -> JsonDict:
    return {
        "report_version": REPORT_VERSION,
        "source": report.source,
        "exit_status": report.exit_status,
        "diagnoses": [diagnosis_to_dict(d) for d in report.diagnoses],
        "context": diagnostic_context_to_dict(report.context),
        "redactions": [
            {
                "label": f.label,
                "detector": f.detector,
                "line": f.line,
                "length": f.length,
                "field": f.field,
            }
            for f in report.redactions
        ],
        "model_note": report.model_note,
        "fix": fix_attempt_to_dict(report.fix) if report.fix else None,
    }


def _redaction_from_dict(data: object, path: str) -> RedactionFinding:
    reader = ObjectReader(data, path)
    finding = RedactionFinding(
        label=reader.text("label"),
        detector=reader.text("detector"),
        line=reader.integer("line"),
        length=reader.integer("length"),
        field=reader.text("field"),
    )
    reader.finish()
    return finding


def report_from_dict(data: object, path: str = "report") -> Report:
    reader = ObjectReader(data, path)
    version = reader.integer("report_version")
    if version != REPORT_VERSION:
        raise SchemaError(f"{path}.report_version", f"unsupported version {version}")
    report = Report(
        source=reader.text("source"),
        exit_status=reader.optional_integer("exit_status"),
        context=diagnostic_context_from_dict(*reader.required("context")),
        diagnoses=tuple(diagnosis_from_dict(d, sub) for d, sub in reader.items("diagnoses")),
        redactions=tuple(_redaction_from_dict(f, sub) for f, sub in reader.items("redactions")),
        model_note=reader.text("model_note"),
        fix=reader.optional_object("fix", fix_attempt_from_dict),
    )
    reader.finish()
    return report


def _origin(diagnosis: Diagnosis) -> str:
    if diagnosis.source is DiagnosisSource.RULE:
        return f"rule: {diagnosis.rule_id}"
    origin = "local model (unverified"
    if diagnosis.confidence_estimate is not None:
        origin += f"; its own confidence estimate: {diagnosis.confidence_estimate:.0%}"
    return origin + ")"


def _diagnosis_lines(diagnosis: Diagnosis) -> list[str]:
    lines = [
        f"[diagnosis] {_origin(diagnosis)}",
        f"Cause: {diagnosis.root_cause}",
        "Evidence:",
        *(f"  - {line.strip()}" for line in diagnosis.evidence),
    ]
    if (remediation := diagnosis.remediation) is not None:
        lines += ["Suggested next step:", f"  {remediation.explanation}"]
        if remediation.display_command:
            risk = remediation.risk.value.replace("_", " ")
            lines.append(f"Command: {remediation.display_command} (risk: {risk})")
        lines.append(f"Verification: {remediation.verification_description}")
    lines += [f"Limitation: {limitation}" for limitation in diagnosis.limitations]
    return lines


def fix_lines(attempt: FixAttempt) -> list[str]:
    ran = "not run" if attempt.exit_status is None else f"exit status {attempt.exit_status}"
    return [
        f"[fix] {attempt.command or 'no command'}: {ran}",
        f"[verify] {attempt.verification.value.replace('_', ' ')}: {attempt.detail}",
    ]


def render(report: Report, *, verbose: bool = False) -> str:
    """The report as text. `verbose` adds the other diagnoses and the reduced output."""
    context = report.context
    size = f"{context.original_bytes} bytes reduced to {context.reduced_bytes}"
    truncated = "; output was truncated, so evidence may be missing" if context.truncated else ""
    lines = [
        f"[privacy] {summarize(report.redactions)}",
        f"[parser] {context.parser_name}: {size}{truncated}",
    ]
    if report.model_note:
        lines.append(f"[llm] {report.model_note}")
    if report.diagnoses:
        best, *others = report.diagnoses
        lines += _diagnosis_lines(best)
        if others and not verbose:
            lines.append(f"Also matched: {', '.join(str(d.rule_id) for d in others)}")
        elif others:
            for other in others:
                lines += ["", *_diagnosis_lines(other)]
    else:
        lines.append("[diagnosis] no rule matched")
        if context.evidence_lines:
            lines.append("Most relevant output:")
            lines += [f"  - {line.strip()}" for line in context.evidence_lines]
    if verbose:
        lines += ["", "Reduced output:", *(f"  {ln}" for ln in context.reduced_text.splitlines())]
    if report.fix is not None:
        lines += fix_lines(report.fix)
    else:
        lines.append("No command was executed automatically.")
    return "\n".join(lines)
