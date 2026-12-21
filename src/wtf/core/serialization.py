"""Conversion between core types and JSON-compatible dicts.

Reading uses the strict ObjectReader (see wtf.core.schema), because the same
code checks untrusted input such as saved history and model output. Invariant
violations found while building an object (for example a confidence of 1.5)
are also reported as SchemaError.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, TypeVar

from wtf.core.errors import SchemaError, ValidationError
from wtf.core.models import (
    CaptureMode,
    Diagnosis,
    DiagnosisSource,
    DiagnosticContext,
    ExecutionRecord,
    Remediation,
    RiskLevel,
)
from wtf.core.schema import ObjectReader

JsonDict = dict[str, Any]
T = TypeVar("T")


def _build(path: str, factory: Callable[[], T]) -> T:
    """Turn invariant violations into SchemaError so callers handle one error type."""
    try:
        return factory()
    except ValidationError as exc:
        raise SchemaError(path, str(exc)) from None


# ExecutionRecord


def execution_record_to_dict(record: ExecutionRecord) -> JsonDict:
    return {
        "command_display": record.command_display,
        "argv": list(record.argv),
        "working_directory": record.working_directory,
        "shell_name": record.shell_name,
        "started_at": record.started_at.isoformat(),
        "duration_ms": record.duration_ms,
        "exit_code": record.exit_code,
        "stdout_text": record.stdout_text,
        "stderr_text": record.stderr_text,
        "stdout_truncated": record.stdout_truncated,
        "stderr_truncated": record.stderr_truncated,
        "stdout_bytes": record.stdout_bytes,
        "stderr_bytes": record.stderr_bytes,
        "capture_mode": record.capture_mode.value,
    }


def execution_record_from_dict(data: object, path: str = "execution_record") -> ExecutionRecord:
    r = ObjectReader(data, path)
    result = _build(
        path,
        lambda: ExecutionRecord(
            command_display=r.text("command_display"),
            argv=r.texts("argv"),
            working_directory=r.text("working_directory"),
            shell_name=r.text("shell_name", default=""),
            started_at=r.timestamp("started_at"),
            duration_ms=r.integer("duration_ms", default=0),
            exit_code=r.optional_integer("exit_code"),
            stdout_text=r.text("stdout_text", default=""),
            stderr_text=r.text("stderr_text", default=""),
            stdout_truncated=r.flag("stdout_truncated", default=False),
            stderr_truncated=r.flag("stderr_truncated", default=False),
            stdout_bytes=r.integer("stdout_bytes", default=0),
            stderr_bytes=r.integer("stderr_bytes", default=0),
            capture_mode=r.enum("capture_mode", CaptureMode, CaptureMode.SUBPROCESS),
        ),
    )
    r.finish()
    return result


# DiagnosticContext


def diagnostic_context_to_dict(context: DiagnosticContext) -> JsonDict:
    return {
        "original_reference": context.original_reference,
        "reduced_text": context.reduced_text,
        "evidence_lines": list(context.evidence_lines),
        "parser_name": context.parser_name,
        "truncated": context.truncated,
        "original_bytes": context.original_bytes,
        "reduced_bytes": context.reduced_bytes,
    }


def diagnostic_context_from_dict(
    data: object, path: str = "diagnostic_context"
) -> DiagnosticContext:
    r = ObjectReader(data, path)
    result = _build(
        path,
        lambda: DiagnosticContext(
            original_reference=r.text("original_reference"),
            reduced_text=r.text("reduced_text"),
            evidence_lines=r.texts("evidence_lines"),
            parser_name=r.text("parser_name"),
            truncated=r.flag("truncated", default=False),
            original_bytes=r.integer("original_bytes", default=0),
            reduced_bytes=r.integer("reduced_bytes", default=0),
        ),
    )
    r.finish()
    return result


# Remediation


def remediation_to_dict(remediation: Remediation) -> JsonDict:
    return {
        "explanation": remediation.explanation,
        "argv": list(remediation.argv),
        "display_command": remediation.display_command,
        "risk": remediation.risk.value,
        "requires_approval": remediation.requires_approval,
        "verification_description": remediation.verification_description,
    }


def remediation_from_dict(data: object, path: str = "remediation") -> Remediation:
    r = ObjectReader(data, path)
    result = _build(
        path,
        lambda: Remediation(
            explanation=r.text("explanation"),
            argv=r.texts("argv", required=False),
            display_command=r.text("display_command", default=""),
            # Missing risk means Unknown, which is the fail-closed choice.
            risk=r.enum("risk", RiskLevel, RiskLevel.UNKNOWN),
            requires_approval=r.flag("requires_approval", default=True),
            verification_description=r.text("verification_description", default=""),
        ),
    )
    r.finish()
    return result


# Diagnosis


def diagnosis_to_dict(diagnosis: Diagnosis) -> JsonDict:
    return {
        "category": diagnosis.category,
        "root_cause": diagnosis.root_cause,
        "evidence": list(diagnosis.evidence),
        "source": diagnosis.source.value,
        "rule_id": diagnosis.rule_id,
        "confidence_estimate": diagnosis.confidence_estimate,
        "remediation": (
            remediation_to_dict(diagnosis.remediation) if diagnosis.remediation else None
        ),
        "limitations": list(diagnosis.limitations),
    }


def diagnosis_from_dict(data: object, path: str = "diagnosis") -> Diagnosis:
    r = ObjectReader(data, path)
    result = _build(
        path,
        lambda: Diagnosis(
            category=r.text("category"),
            root_cause=r.text("root_cause"),
            evidence=r.texts("evidence"),
            source=r.enum("source", DiagnosisSource, DiagnosisSource.RULE),
            rule_id=r.optional_text("rule_id"),
            confidence_estimate=r.optional_number("confidence_estimate"),
            remediation=r.optional_object("remediation", remediation_from_dict),
            limitations=r.texts("limitations", required=False),
        ),
    )
    r.finish()
    return result


# JSON text helpers


def to_json(data: JsonDict) -> str:
    # ASCII output survives any console encoding. NaN and Infinity are not valid JSON.
    return json.dumps(data, ensure_ascii=True, allow_nan=False, indent=2)
