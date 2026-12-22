import os
import shutil
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.privacy.synthetic import fake_secret
from wtf.capture import RunResult
from wtf.core.models import ExecutionRecord, RiskLevel, VerificationStatus
from wtf.privacy import Redactor
from wtf.remediation import FixAttempt, Fixer
from wtf.safety import analyse_text

ORIGINAL = ("make", "build")
PROGRAM = str(Path("/usr/bin/program").absolute())


def result(argv: Sequence[str], exit_code: int | None, **fields: object) -> RunResult:
    record = ExecutionRecord(
        " ".join(argv), tuple(argv), ".", datetime.now(timezone.utc), exit_code=exit_code
    )
    return RunResult(record, **fields)  # type: ignore[arg-type]


class Bench:
    """A Fixer whose commands, answers and messages are under the test's control."""

    def __init__(self, *outcomes: RunResult, answer: bool = True, assume_yes: bool = False) -> None:
        self.outcomes = list(outcomes)
        self.answer = answer
        self.ran: list[tuple[str, ...]] = []
        self.questions = 0
        self.said: list[str] = []
        self.fixer = Fixer(
            run=self._run,
            rerun=self._run,
            say=self.said.append,
            confirm=self._confirm,
            redactor=Redactor(),
            assume_yes=assume_yes,
        )

    def _run(self, argv: Sequence[str]) -> RunResult:
        self.ran.append(tuple(argv))
        return self.outcomes.pop(0)

    def _confirm(self, _question: str) -> bool:
        self.questions += 1
        return self.answer

    def attempt(self, command: str, original: Sequence[str] = ORIGINAL) -> FixAttempt:
        return self.fixer.attempt(analyse_text(command), original)[0]


@pytest.fixture(autouse=True)
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: PROGRAM)


OK = result(["fix"], 0)


@pytest.mark.parametrize(
    ("rerun", "verification"),
    [
        (result(ORIGINAL, 0), VerificationStatus.PASSED),
        (result(ORIGINAL, 2), VerificationStatus.FAILED),
        (result(ORIGINAL, None, timed_out=True), VerificationStatus.INCONCLUSIVE),
        (result(ORIGINAL, None, term_signal=9), VerificationStatus.INCONCLUSIVE),
        (result(ORIGINAL, None, launch_error="gone"), VerificationStatus.INCONCLUSIVE),
    ],
)
def test_the_original_command_decides(rerun: RunResult, verification: VerificationStatus) -> None:
    bench = Bench(OK, rerun)
    attempt = bench.attempt("git fetch origin")
    assert bench.ran == [(PROGRAM, "fetch", "origin"), ORIGINAL]
    assert attempt.approved
    assert attempt.exit_status == 0
    assert attempt.verification is verification


def test_a_failing_fix_is_not_verified() -> None:
    bench = Bench(result(["fix"], 1))
    attempt = bench.attempt("git fetch")
    assert len(bench.ran) == 1
    assert (attempt.exit_status, attempt.verification) == (1, VerificationStatus.NOT_RUN)


def test_declining_runs_nothing() -> None:
    bench = Bench(answer=False)
    attempt = bench.attempt("git fetch")
    assert bench.ran == []
    assert not attempt.approved
    assert attempt.exit_status is None
    assert attempt.verification is VerificationStatus.NOT_RUN


@pytest.mark.parametrize("command", ["rm -rf build", "make install", "ls; id", ""])
def test_refused_commands_are_not_even_asked_about(command: str) -> None:
    bench = Bench(assume_yes=True)
    attempt = bench.attempt(command)
    assert (bench.ran, bench.questions) == ([], 0)
    assert attempt.detail.startswith("refused: ")


def test_yes_skips_the_question_for_read_only_commands_only() -> None:
    bench = Bench(OK, assume_yes=True)
    attempt = bench.attempt("git remote")
    assert (len(bench.ran), bench.questions) == (1, 0)
    assert "cannot fix" in attempt.detail  # so the original command is not rerun

    bench = Bench(assume_yes=True, answer=False)
    bench.attempt("git fetch")
    assert (bench.ran, bench.questions) == ([], 1)


def test_preview_shows_what_will_run() -> None:
    bench = Bench(OK, result(ORIGINAL, 0))
    bench.attempt("git fetch")
    preview = "\n".join(bench.said)
    for expected in ("git fetch", PROGRAM, str(Path.cwd()), "modifies_files", "rerun make build"):
        assert expected in preview


def test_program_changing_after_approval_stops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    programs = iter([PROGRAM, str(Path("/tmp/evil").absolute())])
    monkeypatch.setattr(shutil, "which", lambda _name: next(programs))
    bench = Bench()
    assert "changed after approval" in bench.attempt("git fetch").detail
    assert bench.ran == []


def test_program_from_the_current_folder_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: str(Path.cwd() / name))
    bench = Bench()
    assert "current folder" in bench.attempt("git fetch").detail
    assert (bench.ran, bench.questions) == ([], 0)


@pytest.mark.skipif(os.name != "posix", reason="creating links needs privileges on Windows")
@pytest.mark.parametrize("link_in_project", [True, False])
def test_links_do_not_hide_a_program_from_the_current_folder(
    link_in_project: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    project.mkdir()
    elsewhere.mkdir()
    source, target = (project, elsewhere) if link_in_project else (elsewhere, project)
    (target / "git").write_text("")
    (source / "git").symlink_to(target / "git")
    monkeypatch.chdir(project)
    monkeypatch.setattr(shutil, "which", lambda name: str(source / name))
    assert "current folder" in Bench().attempt("git fetch").detail


def test_missing_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    assert "not installed" in Bench().attempt("git fetch").detail


def test_secrets_in_the_original_command_are_not_shown_but_are_used() -> None:
    secret = fake_secret("fix", length=16)
    original = ("deploy", "--password", secret)
    bench = Bench(OK, result(original, 0))
    attempt = bench.attempt("git fetch", original)
    assert bench.ran[1] == original
    assert secret not in "\n".join(bench.said) + repr(attempt)
    assert attempt.risk is RiskLevel.MODIFIES_FILES
