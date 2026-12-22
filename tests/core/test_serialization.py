import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from wtf.core.errors import SchemaError
from wtf.core.models import (
    CaptureMode,
    Diagnosis,
    DiagnosisSource,
    DiagnosticContext,
    ExecutionRecord,
    Remediation,
    RiskLevel,
)
from wtf.core.schema import parse_json
from wtf.core.serialization import (
    diagnosis_from_dict,
    diagnosis_to_dict,
    diagnostic_context_from_dict,
    diagnostic_context_to_dict,
    execution_record_from_dict,
    execution_record_to_dict,
    remediation_from_dict,
    remediation_to_dict,
    to_json,
)

RECORD = ExecutionRecord(
    command_display="make build",
    argv=("make", "build", "path with spaces", "$HOME;rm -rf /"),
    working_directory="/home/dev/project",
    started_at=datetime(2026, 12, 18, 12, 0, 0, 123000, tzinfo=timezone(timedelta(hours=5.5))),
    duration_ms=1234,
    exit_code=2,
    shell_name="bash",
    stdout_text="building...\n",
    stderr_text="fatal error: 'fmt/core.h' file not found\né中",
    stdout_truncated=False,
    stderr_truncated=True,
    stdout_bytes=12,
    stderr_bytes=90000,
    capture_mode=CaptureMode.PTY,
)

CONTEXT = DiagnosticContext(
    original_reference="session:42",
    reduced_text="fatal error: 'fmt/core.h' file not found",
    evidence_lines=("fatal error: 'fmt/core.h' file not found",),
    parser_name="gcc_clang",
    truncated=True,
    original_bytes=41800,
    reduced_bytes=512,
)

REMEDIATION = Remediation(
    explanation="Inspect the project's dependency configuration.",
    argv=("cmake", "--build", "build"),
    display_command="cmake --build build",
    risk=RiskLevel.MODIFIES_FILES,
    requires_approval=True,
    verification_description="Rerun `make build`.",
)

DIAGNOSIS = Diagnosis(
    category="compiler",
    root_cause="Header file was not found in the active include paths.",
    evidence=("fatal error: 'fmt/core.h' file not found",),
    source=DiagnosisSource.RULE,
    rule_id="compiler.missing_header",
    confidence_estimate=0.9,
    remediation=REMEDIATION,
    limitations=("Package manager not identified.",),
)

CASES: list[tuple[Any, Any, Any]] = [
    (RECORD, execution_record_to_dict, execution_record_from_dict),
    (CONTEXT, diagnostic_context_to_dict, diagnostic_context_from_dict),
    (REMEDIATION, remediation_to_dict, remediation_from_dict),
    (DIAGNOSIS, diagnosis_to_dict, diagnosis_from_dict),
]


@pytest.mark.parametrize(("obj", "to_dict", "from_dict"), CASES)
def test_round_trip_through_json_text(obj: Any, to_dict: Any, from_dict: Any) -> None:
    text = to_json(to_dict(obj))
    assert from_dict(parse_json(text)) == obj


@pytest.mark.parametrize(("obj", "to_dict", "from_dict"), CASES)
def test_unknown_field_is_rejected(obj: Any, to_dict: Any, from_dict: Any) -> None:
    data = to_dict(obj)
    data["surprise"] = 1
    with pytest.raises(SchemaError, match=r"unknown field.*surprise"):
        from_dict(data)


@pytest.mark.parametrize("data", [None, [], "text", 3])
def test_non_object_is_rejected(data: object) -> None:
    with pytest.raises(SchemaError, match="expected an object"):
        diagnosis_from_dict(data)


def test_round_trip_diagnosis_without_optionals() -> None:
    diagnosis = Diagnosis("git", "Remote has new commits.", (), rule_id="git.non_fast_forward")
    assert diagnosis_from_dict(diagnosis_to_dict(diagnosis)) == diagnosis


def test_missing_required_field_reports_path() -> None:
    data = diagnosis_to_dict(DIAGNOSIS)
    del data["root_cause"]
    with pytest.raises(SchemaError) as info:
        diagnosis_from_dict(data)
    assert info.value.path == "diagnosis.root_cause"


def test_nested_error_reports_full_path() -> None:
    data = diagnosis_to_dict(DIAGNOSIS)
    data["remediation"]["risk"] = "totally_safe"
    with pytest.raises(SchemaError) as info:
        diagnosis_from_dict(data)
    assert info.value.path == "diagnosis.remediation.risk"
    assert "read_only" in info.value.problem


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("duration_ms", True),  # bool is not accepted as a number
        ("duration_ms", 1.5),
        ("duration_ms", "10"),
        ("exit_code", "2"),
        ("argv", "make build"),  # a string is not an argv list
        ("argv", ["make", 3]),
        ("stdout_truncated", 1),
        ("started_at", "yesterday"),
        ("started_at", "2026-12-18T12:00:00"),  # no timezone
        ("capture_mode", "telepathy"),
    ],
)
def test_wrong_types_are_rejected(field: str, bad_value: object) -> None:
    data = execution_record_to_dict(RECORD)
    data[field] = bad_value
    with pytest.raises(SchemaError) as info:
        execution_record_from_dict(data)
    assert info.value.path == f"execution_record.{field}"


def test_invariant_violation_becomes_schema_error() -> None:
    data = diagnosis_to_dict(DIAGNOSIS)
    data["confidence_estimate"] = 1.5
    with pytest.raises(SchemaError, match="between 0 and 1"):
        diagnosis_from_dict(data)


def test_untrusted_remediation_cannot_skip_approval() -> None:
    # Model output claiming a risky command needs no approval is refused.
    data = {"explanation": "clean up", "argv": ["rm", "-rf", "/"], "requires_approval": False}
    with pytest.raises(SchemaError, match="approval"):
        remediation_from_dict(data)


def test_missing_risk_defaults_to_unknown() -> None:
    remediation = remediation_from_dict({"explanation": "do something"})
    assert remediation.risk is RiskLevel.UNKNOWN
    assert remediation.requires_approval


def test_llm_style_response_parses() -> None:
    # The shape a local model is asked to return.
    data = {
        "category": "dependency_error",
        "root_cause": "A required dependency appears unavailable.",
        "evidence": ["compiler output reports missing header"],
        "source": "local_llm",
        "confidence_estimate": 0.62,
        "limitations": ["Project dependency manager was not identified."],
    }
    diagnosis = diagnosis_from_dict(data)
    assert diagnosis.source is DiagnosisSource.LOCAL_LLM
    assert diagnosis.confidence_estimate == pytest.approx(0.62)


def test_invalid_json_error_does_not_echo_content() -> None:
    secret_text = '{"token": "example-value"'
    with pytest.raises(SchemaError) as info:
        parse_json(secret_text)
    assert "example-value" not in str(info.value)


@pytest.mark.parametrize("text", ["[" * 100_000, '{"a": ' * 100_000])
def test_absurd_json_is_a_schema_error(text: str) -> None:
    with pytest.raises(SchemaError):
        parse_json(text)


@pytest.mark.parametrize("number", ["1e999", "NaN", "1" + "0" * 400])
def test_numbers_must_be_finite(number: str) -> None:
    text = to_json(diagnosis_to_dict(DIAGNOSIS)).replace("0.9", number)
    with pytest.raises(SchemaError, match="finite"):
        diagnosis_from_dict(parse_json(text))


def test_to_json_rejects_nan() -> None:
    with pytest.raises(ValueError):
        to_json({"value": float("nan")})


def test_enum_values_are_stable() -> None:
    # These strings are part of the JSON contract; changing them breaks saved data.
    assert json.loads(to_json(remediation_to_dict(REMEDIATION)))["risk"] == "modifies_files"
    assert [s.value for s in DiagnosisSource] == ["rule", "local_llm"]
