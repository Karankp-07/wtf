"""Conversion between core types and JSON-compatible dicts.

Writing is straightforward. Reading is strict, because the same code will
check untrusted input later (saved history, rule files, model output):

* unknown fields are rejected,
* missing required fields are rejected,
* wrong types are rejected (including `true` where a number is expected),
* invalid enum values are rejected.

Every problem raises SchemaError with the path of the offending field.
Invariant violations found while building the object (for example a
confidence of 1.5) are also reported as SchemaError.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import Enum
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

JsonDict = dict[str, Any]
E = TypeVar("E", bound=Enum)
T = TypeVar("T")

_MISSING = object()


class _Reader:
    """Reads typed fields from one JSON object and tracks which were used."""

    def __init__(self, data: object, path: str) -> None:
        if not isinstance(data, Mapping):
            raise SchemaError(path, "expected an object")
        self._data: Mapping[str, object] = data
        self._path = path
        self._used: set[str] = set()

    def _get(self, key: str, required: bool) -> object:
        self._used.add(key)
        value = self._data.get(key, _MISSING)
        if value is _MISSING and required:
            raise SchemaError(self._sub(key), "missing required field")
        return value

    def _sub(self, key: str) -> str:
        return f"{self._path}.{key}"

    def text(self, key: str, default: str | None = None) -> str:
        value = self._get(key, required=default is None)
        if value is _MISSING:
            assert default is not None
            return default
        if not isinstance(value, str):
            raise SchemaError(self._sub(key), "expected a string")
        return value

    def optional_text(self, key: str) -> str | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if not isinstance(value, str):
            raise SchemaError(self._sub(key), "expected a string or null")
        return value

    def flag(self, key: str, default: bool) -> bool:
        value = self._get(key, required=False)
        if value is _MISSING:
            return default
        if not isinstance(value, bool):
            raise SchemaError(self._sub(key), "expected true or false")
        return value

    def integer(self, key: str, default: int | None = None) -> int:
        value = self._get(key, required=default is None)
        if value is _MISSING:
            assert default is not None
            return default
        # bool is a subclass of int in Python; `true` is not a valid number here.
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(self._sub(key), "expected an integer")
        return value

    def optional_integer(self, key: str) -> int | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(self._sub(key), "expected an integer or null")
        return value

    def optional_number(self, key: str) -> float | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SchemaError(self._sub(key), "expected a number or null")
        return float(value)

    def texts(self, key: str, required: bool = True) -> tuple[str, ...]:
        value = self._get(key, required=required)
        if value is _MISSING:
            return ()
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise SchemaError(self._sub(key), "expected a list of strings")
        return tuple(value)

    def enum(self, key: str, enum_type: type[E], default: E) -> E:
        value = self._get(key, required=False)
        if value is _MISSING:
            return default
        try:
            return enum_type(value)
        except ValueError:
            allowed = ", ".join(str(m.value) for m in enum_type)
            raise SchemaError(self._sub(key), f"expected one of: {allowed}") from None

    def timestamp(self, key: str) -> datetime:
        raw = self.text(key)
        try:
            value = datetime.fromisoformat(raw)
        except ValueError:
            raise SchemaError(self._sub(key), "expected an ISO 8601 timestamp") from None
        if value.tzinfo is None:
            raise SchemaError(self._sub(key), "timestamp must include a timezone")
        return value

    def optional_object(self, key: str, parse: Callable[[object, str], T]) -> T | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        return parse(value, self._sub(key))

    def finish(self) -> None:
        """Reject any field that was not read."""
        unknown = sorted(set(self._data) - self._used)
        if unknown:
            raise SchemaError(self._path, f"unknown field(s): {', '.join(unknown)}")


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
    r = _Reader(data, path)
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
    r = _Reader(data, path)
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
    r = _Reader(data, path)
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
    r = _Reader(data, path)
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
    # allow_nan=False: NaN and Infinity are not valid JSON.
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)


def parse_json(text: str, path: str = "$") -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        # Report position only; the text itself may contain secrets.
        raise SchemaError(path, f"invalid JSON at line {exc.lineno}, column {exc.colno}") from None
