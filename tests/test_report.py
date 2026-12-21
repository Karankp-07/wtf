import json
import os
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from wtf import history
from wtf.core.errors import MissingInputError, SchemaError
from wtf.core.models import (
    Diagnosis,
    DiagnosticContext,
    Remediation,
    RiskLevel,
    VerificationStatus,
)
from wtf.core.schema import parse_json
from wtf.core.serialization import to_json
from wtf.privacy import RedactionFinding
from wtf.remediation import FixAttempt
from wtf.report import Report, render, report_from_dict, report_to_dict

CONTEXT = DiagnosticContext("make", "one\nerror: two", ("error: two",), "fallback", False, 900, 14)


def diagnosis(rule_id: str) -> Diagnosis:
    return Diagnosis(
        category="demo",
        root_cause=f"cause of {rule_id}",
        evidence=("  error: two",),
        rule_id=rule_id,
        remediation=Remediation("do this", verification_description="rerun it"),
        limitations=("may be wrong",),
    )


REPORT = Report(
    source="make build",
    exit_status=2,
    context=CONTEXT,
    diagnoses=(diagnosis("demo.first"), diagnosis("demo.second")),
    redactions=(RedactionFinding("PASSWORD", "context", 3, 12, "command"),),
)
FIXED = replace(
    REPORT,
    fix=FixAttempt(
        "git fetch", RiskLevel.MODIFIES_FILES, True, 0, VerificationStatus.FAILED, "still fails"
    ),
)
NO_MATCH = Report("build.log", None, CONTEXT, (), ())


@pytest.mark.parametrize("report", [REPORT, FIXED, NO_MATCH])
def test_round_trip(report: Report) -> None:
    assert report_from_dict(parse_json(to_json(report_to_dict(report)))) == report


def test_unsupported_version_is_rejected() -> None:
    with pytest.raises(SchemaError, match="report_version"):
        report_from_dict({**report_to_dict(REPORT), "report_version": 99})


def test_render_shows_the_best_diagnosis_and_names_the_others() -> None:
    text = render(REPORT)
    assert "redacted 1 likely secret (PASSWORD x1)" in text
    assert "900 bytes reduced to 14" in text
    assert "Cause: cause of demo.first" in text
    assert "  - error: two" in text
    assert "  do this" in text
    assert "Verification: rerun it" in text
    assert "Limitation: may be wrong" in text
    assert "Also matched: demo.second" in text
    assert "cause of demo.second" not in text
    assert text.endswith("No command was executed automatically.")


def test_verbose_render_adds_other_diagnoses_and_reduced_output() -> None:
    text = render(REPORT, verbose=True)
    assert "cause of demo.second" in text
    assert "Reduced output:\n  one\n  error: two" in text


def test_render_includes_a_fix_attempt() -> None:
    text = render(FIXED)
    assert "[fix] git fetch: exit status 0" in text
    assert text.endswith("[verify] failed: still fails")
    assert "No command was executed" not in text


def test_render_without_a_match_still_shows_evidence() -> None:
    text = render(NO_MATCH)
    assert "no rule matched" in text
    assert "  - error: two" in text


def test_render_says_when_output_was_truncated() -> None:
    context = DiagnosticContext("x", "error", (), "fallback", truncated=True)
    assert "output was truncated" in render(Report("x", 1, context, (), ()))


class TestHistory:
    def test_saves_and_replaces_the_last_report(self, tmp_path: Path) -> None:
        directory = tmp_path / "new" / "state"
        history.save_report(NO_MATCH, directory)
        history.save_report(REPORT, directory)
        assert history.load_report(directory) == REPORT
        assert [p.name for p in directory.iterdir()] == ["last_report.json"]

    @pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
    def test_only_the_owner_can_read_it(self, tmp_path: Path) -> None:
        history.save_report(REPORT, tmp_path)
        mode = stat.S_IMODE((tmp_path / "last_report.json").stat().st_mode)
        assert mode == 0o600

    def test_nothing_saved_yet(self, tmp_path: Path) -> None:
        with pytest.raises(MissingInputError):
            history.load_report(tmp_path)

    def test_unreadable_file_is_reported(self, tmp_path: Path) -> None:
        (tmp_path / "last_report.json").write_bytes(b"\xff")
        with pytest.raises(SchemaError, match="cannot be read"):
            history.load_report(tmp_path)

    def test_damaged_file_is_reported(self, tmp_path: Path) -> None:
        (tmp_path / "last_report.json").write_text(json.dumps({"report_version": 1}))
        with pytest.raises(SchemaError, match=r"last_report\.json\.source"):
            history.load_report(tmp_path)
