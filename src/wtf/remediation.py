"""Run an approved fix, then check whether the original failure is gone.

This is the only place that runs a command the user did not start themselves.
A command is classified, previewed and approved first, checked again right
before it starts, and run without a shell. Whether it worked is decided by
rerunning the original command, not by the fix's own exit status.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from wtf.capture import RunResult
from wtf.core.models import RiskLevel, VerificationStatus
from wtf.core.schema import ObjectReader
from wtf.core.serialization import JsonDict
from wtf.privacy import Redactor
from wtf.safety import CommandAnalysis, Decision, decide


@dataclass(frozen=True, slots=True)
class FixAttempt:
    """What was proposed, approved and run. Holds redacted text only."""

    command: str
    risk: RiskLevel
    approved: bool
    # Exit status of the fix. None when it was not run.
    exit_status: int | None
    verification: VerificationStatus
    detail: str


def fix_attempt_to_dict(attempt: FixAttempt) -> JsonDict:
    return {
        "command": attempt.command,
        "risk": attempt.risk.value,
        "approved": attempt.approved,
        "exit_status": attempt.exit_status,
        "verification": attempt.verification.value,
        "detail": attempt.detail,
    }


def fix_attempt_from_dict(data: object, path: str) -> FixAttempt:
    reader = ObjectReader(data, path)
    attempt = FixAttempt(
        command=reader.text("command"),
        risk=reader.enum("risk", RiskLevel, RiskLevel.UNKNOWN),
        approved=reader.flag("approved", default=False),
        exit_status=reader.optional_integer("exit_status"),
        verification=reader.enum(
            "verification", VerificationStatus, VerificationStatus.INCONCLUSIVE
        ),
        detail=reader.text("detail"),
    )
    reader.finish()
    return attempt


def _verify(rerun: RunResult) -> tuple[VerificationStatus, str]:
    if rerun.launch_error is not None:
        return VerificationStatus.INCONCLUSIVE, "the original command could not be started"
    if rerun.timed_out or rerun.record.exit_code is None:
        return VerificationStatus.INCONCLUSIVE, "the original command did not finish"
    if rerun.record.exit_code == 0:
        return VerificationStatus.PASSED, "the original command now succeeds"
    return (
        VerificationStatus.FAILED,
        f"the original command still fails with status {rerun.record.exit_code}",
    )


class Fixer:
    def __init__(
        self,
        *,
        run: Callable[[Sequence[str]], RunResult],
        rerun: Callable[[Sequence[str]], RunResult],
        say: Callable[[str], None],
        confirm: Callable[[str], bool],
        redactor: Redactor,
        assume_yes: bool,
    ) -> None:
        self._run = run
        self._rerun = rerun
        self._say = say
        self._confirm = confirm
        self._redactor = redactor
        self._assume_yes = assume_yes

    def _show(self, argv: Sequence[str]) -> str:
        return " ".join(self._redactor.redact_argv(argv)[0])

    def attempt(
        self, fix: CommandAnalysis, original: Sequence[str]
    ) -> tuple[FixAttempt, RunResult | None]:
        """Try `fix`, then rerun `original`. Also returns the rerun, if there was one."""
        approved = False
        status: int | None = None

        def finish(verification: VerificationStatus, detail: str) -> FixAttempt:
            return FixAttempt(
                self._show(fix.argv), fix.risk, approved, status, verification, detail
            )

        decision = decide(fix.risk, assume_yes=self._assume_yes)
        if decision is Decision.DENY:
            return finish(VerificationStatus.NOT_RUN, f"refused: {fix.reason}"), None
        program = shutil.which(fix.argv[0])
        if program is None:
            return finish(VerificationStatus.NOT_RUN, f"{fix.argv[0]} is not installed"), None
        # A project must not be able to supply its own `git` or `pip`, directly or
        # through a link.
        folders = {os.path.dirname(program), os.path.dirname(os.path.realpath(program))}
        if os.path.realpath(os.curdir) in map(os.path.realpath, folders):
            detail = f"refused: {fix.argv[0]} comes from the current folder"
            return finish(VerificationStatus.NOT_RUN, detail), None

        read_only = fix.risk is RiskLevel.READ_ONLY
        self._say(f"[fix] command:   {self._show(fix.argv)}")
        self._say(f"[fix] program:   {program}")
        self._say(f"[fix] directory: {Path.cwd()}")
        self._say(f"[fix] risk:      {fix.risk.value}: {fix.reason}")
        if not read_only:
            self._say(f"[fix] then:      rerun {self._show(original)}")
        if decision is Decision.ASK and not self._confirm("[fix] Run this? [y/N] "):
            return finish(VerificationStatus.NOT_RUN, "not approved"), None
        approved = True

        # Time has passed since the preview: the approved program must be the one that runs.
        if shutil.which(fix.argv[0]) != program:
            return finish(VerificationStatus.NOT_RUN, "the program changed after approval"), None
        result = self._run([program, *fix.argv[1:]])
        status = result.wrapper_exit_code
        if status != 0:
            return finish(VerificationStatus.NOT_RUN, "the fix itself failed"), None
        if read_only:
            detail = "a read-only command cannot fix the failure"
            return finish(VerificationStatus.NOT_RUN, detail), None
        rerun = self._rerun(original)
        return finish(*_verify(rerun)), rerun
