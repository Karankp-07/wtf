from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from wtf.core.errors import ValidationError
from wtf.core.models import (
    Diagnosis,
    DiagnosisSource,
    DiagnosticContext,
    ExecutionRecord,
    Remediation,
    RiskLevel,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def make_record(**overrides: object) -> ExecutionRecord:
    fields: dict[str, object] = {
        "command_display": "make build",
        "argv": ("make", "build"),
        "working_directory": "/tmp/project",
        "started_at": NOW,
    }
    fields.update(overrides)
    return ExecutionRecord(**fields)  # type: ignore[arg-type]


class TestExecutionRecord:
    def test_defaults(self) -> None:
        record = make_record()
        assert record.exit_code is None
        assert not record.succeeded
        assert not record.stdout_truncated

    def test_succeeded_only_for_exit_zero(self) -> None:
        assert make_record(exit_code=0).succeeded
        assert not make_record(exit_code=2).succeeded

    def test_is_immutable(self) -> None:
        record = make_record()
        with pytest.raises(FrozenInstanceError):
            record.exit_code = 1  # type: ignore[misc]

    def test_rejects_naive_timestamp(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            make_record(started_at=datetime(2026, 12, 18, 12, 0))

    @pytest.mark.parametrize("field", ["stdout_bytes", "stderr_bytes"])
    def test_rejects_negative_byte_counts(self, field: str) -> None:
        with pytest.raises(ValidationError, match="byte counts"):
            make_record(**{field: -1})

    def test_rejects_negative_duration(self) -> None:
        with pytest.raises(ValidationError, match="duration"):
            make_record(duration_ms=-1)


class TestDiagnosticContext:
    def test_reduction_ratio(self) -> None:
        ctx = DiagnosticContext("mem:1", "x", ("x",), "fallback", False, 1000, 250)
        assert ctx.reduction_ratio == pytest.approx(0.75)

    def test_reduction_ratio_of_empty_input_is_zero(self) -> None:
        assert DiagnosticContext("mem:1", "", (), "fallback").reduction_ratio == 0.0

    @pytest.mark.parametrize("field", ["original_bytes", "reduced_bytes"])
    def test_rejects_negative_byte_counts(self, field: str) -> None:
        kwargs = {"original_bytes": 10, "reduced_bytes": 5, field: -1}
        with pytest.raises(ValidationError):
            DiagnosticContext("mem:1", "", (), "fallback", **kwargs)

    def test_requires_parser_name(self) -> None:
        with pytest.raises(ValidationError, match="parser_name"):
            DiagnosticContext("mem:1", "", (), "")


class TestRemediation:
    def test_defaults_fail_closed(self) -> None:
        remediation = Remediation("Inspect the include paths.")
        assert remediation.risk is RiskLevel.UNKNOWN
        assert remediation.requires_approval

    def test_read_only_may_skip_approval(self) -> None:
        remediation = Remediation(
            "Show status", ("git", "status"), risk=RiskLevel.READ_ONLY, requires_approval=False
        )
        assert not remediation.requires_approval

    @pytest.mark.parametrize(
        "risk", [RiskLevel.MODIFIES_FILES, RiskLevel.HIGH_RISK, RiskLevel.UNKNOWN]
    )
    def test_risky_remediation_must_require_approval(self, risk: RiskLevel) -> None:
        with pytest.raises(ValidationError, match="approval"):
            Remediation("fix", ("rm", "-rf", "build"), risk=risk, requires_approval=False)


class TestDiagnosis:
    def test_rule_diagnosis_needs_rule_id(self) -> None:
        with pytest.raises(ValidationError, match="rule_id"):
            Diagnosis("git", "Remote has new commits.", ("non-fast-forward",))

    def test_llm_diagnosis_without_rule_id(self) -> None:
        diagnosis = Diagnosis(
            "dependency_error",
            "A dependency appears unavailable.",
            (),
            source=DiagnosisSource.LOCAL_LLM,
            confidence_estimate=0.62,
        )
        assert diagnosis.rule_id is None

    @pytest.mark.parametrize("value", [-0.1, 1.5, float("nan"), float("inf")])
    def test_rejects_out_of_range_confidence(self, value: float) -> None:
        with pytest.raises(ValidationError, match="confidence"):
            Diagnosis("x", "y", (), source=DiagnosisSource.LOCAL_LLM, confidence_estimate=value)

    @pytest.mark.parametrize("field", ["category", "root_cause"])
    def test_rejects_empty_text(self, field: str) -> None:
        kwargs = {"category": "git", "root_cause": "cause", field: ""}
        with pytest.raises(ValidationError):
            Diagnosis(evidence=(), rule_id="git.x", **kwargs)
