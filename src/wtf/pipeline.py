"""Analysis of a failure: clean, redact, reduce, then diagnose.

Terminal codes are removed before redaction, because one inside a secret would
hide it. Every later step only sees redacted text. Rules are tried before the
model, which is asked only when it is enabled and no rule matched.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from wtf.capture import BoundedCapture, RunResult
from wtf.config import Config
from wtf.core.errors import ModelError
from wtf.core.exit_codes import ExitCode
from wtf.core.models import Diagnosis, DiagnosticContext
from wtf.core.text import clean_line, clean_text
from wtf.diagnosis import diagnose, load_builtin_rules
from wtf.llm import OllamaClient, diagnose_with_model
from wtf.parsing import reduce_log
from wtf.privacy import RedactionConfig, RedactionFinding, Redactor
from wtf.report import Report
from wtf.safety import analyse_text

_READ_CHUNK_BYTES = 64 * 1024


def _with_risk(diagnosis: Diagnosis) -> Diagnosis:
    """Judge the suggested command independently of whoever suggested it."""
    remediation = diagnosis.remediation
    if remediation is None or not remediation.display_command:
        return diagnosis
    risk = analyse_text(remediation.display_command).risk
    return replace(diagnosis, remediation=replace(remediation, risk=risk))


def make_redactor(config: Config) -> Redactor:
    if config.mask_paths:
        return Redactor(RedactionConfig.for_current_user(entropy=config.redact_entropy))
    return Redactor(RedactionConfig(entropy=config.redact_entropy))


def printable(message: str, redactor: Redactor) -> str:
    """`message` made safe to show or store: without terminal codes or likely secrets."""
    return redactor.redact(clean_text(message)).text


class Analyser:
    """Everything needed to analyse a failure, loaded and checked up front."""

    def __init__(self, config: Config) -> None:
        self._max_output_bytes = config.max_output_bytes
        self._rules = load_builtin_rules()
        self.redactor = make_redactor(config)
        self._model = (
            OllamaClient(config.llm_url, config.llm_model, config.llm_timeout)
            if config.llm_enabled
            else None
        )

    def analyse_run(self, result: RunResult) -> Report:
        """Analyse a finished command from its stdout followed by its stderr."""
        record = result.record
        argv, command_findings = self.redactor.redact_argv(record.argv)
        parts = [record.stdout_text, record.stderr_text, result.launch_error or ""]
        return self._analyse(
            "\n".join(part.rstrip("\n") for part in parts if part),
            source=" ".join(argv),
            exit_status=result.wrapper_exit_code,
            truncated=record.stdout_truncated or record.stderr_truncated,
            # A command that never started has only our own message as output.
            original_bytes=(
                None if result.launch_error else record.stdout_bytes + record.stderr_bytes
            ),
            command_findings=command_findings,
        )

    def analyse_file(self, path: Path) -> Report:
        """Analyse a saved log. Large files are bounded the same way as captured output."""
        capture = BoundedCapture(self._max_output_bytes)
        with path.open("rb") as file:
            while chunk := file.read(_READ_CHUNK_BYTES):
                capture.add(chunk)
        return self._analyse(
            capture.text(),
            source=clean_line(path.name),
            exit_status=None,
            truncated=capture.truncated,
            original_bytes=capture.total_bytes,
        )

    def _analyse(
        self,
        text: str,
        *,
        source: str,
        exit_status: int | None,
        truncated: bool,
        original_bytes: int | None,
        command_findings: tuple[RedactionFinding, ...] = (),
    ) -> Report:
        redaction = self.redactor.redact(clean_text(text))
        context = reduce_log(
            redaction.text,
            reference=source,
            source_truncated=truncated,
            original_bytes=original_bytes,
        ).context
        diagnoses: tuple[Diagnosis, ...] = ()
        model_note = ""
        if exit_status != ExitCode.SUCCESS:
            diagnoses = diagnose(context, self._rules)
            if not diagnoses and context.evidence_lines:
                diagnoses, model_note = self._ask_model(context)
        return Report(
            source=source,
            exit_status=exit_status,
            context=context,
            diagnoses=tuple(_with_risk(diagnosis) for diagnosis in diagnoses),
            redactions=(*command_findings, *redaction.findings),
            model_note=model_note,
        )

    def _ask_model(self, context: DiagnosticContext) -> tuple[tuple[Diagnosis, ...], str]:
        """The model's diagnosis, if any, and a note saying what was sent where."""
        if self._model is None:
            return (), ""
        note = f"sent {context.reduced_bytes} bytes of redacted output to local model "
        note += self._model.name
        try:
            return (diagnose_with_model(self._model, context),), note
        except ModelError as exc:
            return (), f"asked local model {self._model.name}: {exc}"
