import json
from typing import Any

import pytest

from wtf.core.models import DiagnosisSource, DiagnosticContext, RiskLevel
from wtf.diagnosis import diagnose, load_builtin_rules, load_rules
from wtf.diagnosis.engine import MAX_VALUE_CHARS
from wtf.diagnosis.rules import RuleSet

BUILTIN = load_builtin_rules()


def context(text: str, evidence: tuple[str, ...] = ()) -> DiagnosticContext:
    return DiagnosticContext("test", text, evidence, "fallback")


def rule(rule_id: str, match: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "id": rule_id,
        "category": "demo",
        "title": rule_id,
        "match": match,
        "root_cause": extra.pop("root_cause", "cause"),
        "next_step": "step",
        "verification": "check",
        **extra,
    }


def rule_set(*rules: dict[str, Any]) -> RuleSet:
    return load_rules(json.dumps({"format_version": 1, "rules": list(rules)}))


@pytest.mark.parametrize(
    ("line", "rule_id", "mentions"),
    [
        (
            "Error: listen EADDRINUSE: address already in use 0.0.0.0:8080",
            "process.address_in_use",
            "8080",
        ),
        ("OSError: [Errno 98] Address already in use", "process.address_in_use", "not shown"),
        ("bind: address already in use (port 5432)", "process.address_in_use", "5432"),
        ("zsh: command not found: kubectl", "shell.command_not_found", "kubectl"),
        (
            "'node' is not recognized as an internal or external command,",
            "shell.command_not_found",
            "node",
        ),
        (
            "cp: cannot open '/etc/shadow' for reading: Permission denied",
            "filesystem.permission_denied",
            "/etc/shadow",
        ),
        ("bash: ./deploy.sh: Permission denied", "filesystem.permission_denied", "./deploy.sh"),
        (" ! [rejected]        dev -> dev (fetch first)", "git.non_fast_forward", "dev"),
        ("sh: 1: tsc: not found", "shell.command_not_found", "tsc"),
        ("Command 'python' not found, did you mean:", "shell.command_not_found", "python"),
        ("ImportError: No module named yaml", "python.module_missing", "yaml"),
        (
            "main.c:1:10: fatal error: 'openssl/ssl.h' file not found",
            "compiler.missing_header",
            "openssl/ssl.h",
        ),
        ("ld.lld: error: undefined symbol: compress2", "linker.undefined_reference", "compress2"),
        ("/usr/bin/ld: cannot find -lz: No such file or directory", "linker.missing_library", "z"),
        (
            "The command '/bin/sh -c make' returned a non-zero code: 2",
            "docker.build_step_failed",
            "/bin/sh -c make",
        ),
        (
            "npm ERR! notarget No matching version found for left-pad@9.9.9.",
            "npm.package_resolution",
            "satisfy left-pad@9.9.9 together",
        ),
        (
            "ERROR: No matching distribution found for torch==0.1",
            "pip.no_matching_distribution",
            "torch==0.1",
        ),
    ],
)
def test_builtin_rule_matches(line: str, rule_id: str, mentions: str) -> None:
    (diagnosis, *_) = diagnose(context(f"some output\n{line}\nmore output"), BUILTIN)
    assert diagnosis.rule_id == rule_id
    assert diagnosis.source is DiagnosisSource.RULE
    assert mentions in diagnosis.root_cause
    assert diagnosis.evidence == (line,)


@pytest.mark.parametrize(
    "text",
    [
        "git@github.com: Permission denied (publickey).",
        "Got permission denied while trying to connect to the Docker daemon socket",
        "cc1: fatal error: missing.c: No such file or directory",  # a source, not a header
        "ImportError: /x/foo.so: undefined symbol: _ZN3fooEv",  # at run time, not link time
        "ERROR: failed to solve: failed to read dockerfile: open Dockerfile",  # no step ran
        "Build finished with 0 errors.",
        "Checking ports... all free",
        "Installing collected packages: requests",
        "",
    ],
)
def test_no_rule_matches(text: str) -> None:
    assert diagnose(context(text), BUILTIN) == ()


def test_rule_command_is_passed_on_without_judging_it() -> None:
    (diagnosis,) = diagnose(context("OSError: Address already in use"), BUILTIN)
    assert diagnosis.remediation is not None
    assert diagnosis.remediation.argv == ("ss", "-ltnp")
    assert diagnosis.remediation.risk is RiskLevel.UNKNOWN


def test_diagnosis_proposes_a_step_but_no_command() -> None:
    (diagnosis,) = diagnose(context("ModuleNotFoundError: No module named 'flask'"), BUILTIN)
    remediation = diagnosis.remediation
    assert remediation is not None
    assert remediation.explanation
    assert remediation.verification_description
    assert remediation.argv == ()
    assert remediation.risk is RiskLevel.UNKNOWN
    assert remediation.requires_approval


def test_rule_ranked_higher_in_evidence_wins() -> None:
    rules = rule_set(rule("demo.first", {"any": ["alpha"]}), rule("demo.second", {"any": ["beta"]}))
    text = "alpha failed\nbeta failed"
    ranked = [d.rule_id for d in diagnose(context(text, ("beta failed", "alpha failed")), rules)]
    assert ranked == ["demo.second", "demo.first"]


def test_more_specific_rule_wins_a_tie() -> None:
    rules = rule_set(
        rule("demo.general", {"any": ["error"]}),
        rule("demo.specific", {"all": ["error", "disk"]}),
    )
    ranked = [d.rule_id for d in diagnose(context("error: disk full"), rules)]
    assert ranked == ["demo.specific", "demo.general"]


def test_file_order_breaks_remaining_ties() -> None:
    rules = rule_set(rule("demo.one", {"any": ["boom"]}), rule("demo.two", {"any": ["boom"]}))
    assert [d.rule_id for d in diagnose(context("boom"), rules)] == ["demo.one", "demo.two"]


def test_all_requires_every_pattern() -> None:
    rules = rule_set(rule("demo.both", {"all": ["alpha", "beta"]}))
    assert diagnose(context("alpha only"), rules) == ()
    assert diagnose(context("alpha\nbeta"), rules)[0].evidence == ("alpha", "beta")


def test_none_excludes_a_match() -> None:
    rules = rule_set(rule("demo.denied", {"any": ["denied"], "none": ["publickey"]}))
    assert diagnose(context("access denied"), rules)
    assert diagnose(context("access denied\n(publickey)"), rules) == ()


@pytest.mark.parametrize(
    ("anywhere", "text", "expected"),
    [
        (False, "name=other\nfailed name=matched", "matched"),
        (False, "name=other\nfailed", "unknown"),
        (True, "name=other\nfailed name=matched", "matched"),
        (True, "name=other\nfailed", "other"),
        (True, "failed", "unknown"),
    ],
)
def test_extraction_scope(anywhere: bool, text: str, expected: str) -> None:
    name = {"patterns": [r"name=(?P<name>\w+)"], "default": "unknown", "anywhere": anywhere}
    rules = rule_set(
        rule("demo.x", {"any": ["failed"]}, extract={"name": name}, root_cause="{name}")
    )
    assert diagnose(context(text), rules)[0].root_cause == expected


def test_optional_group_that_did_not_take_part_uses_the_default() -> None:
    extract = {"name": {"patterns": ["(?P<name>alpha)|beta"], "default": "unknown"}}
    rules = rule_set(rule("demo.x", {"any": ["beta"]}, extract=extract, root_cause="{name}"))
    assert diagnose(context("beta"), rules)[0].root_cause == "unknown"


def test_strongest_evidence_survives_the_cap() -> None:
    lines = [f"err {i}" for i in range(10)]
    rules = rule_set(rule("demo.x", {"any": ["err"]}))
    (diagnosis,) = diagnose(context("\n".join(lines), ("err 9",)), rules)
    assert diagnosis.evidence[0] == "err 9"


def test_extracted_values_are_capped() -> None:
    extract = {"name": {"patterns": [r"name=(?P<name>\w+)"], "default": "unknown"}}
    rules = rule_set(rule("demo.x", {"any": ["failed"]}, extract=extract, root_cause="{name}"))
    (diagnosis,) = diagnose(context("failed name=" + "a" * 500), rules)
    assert diagnosis.root_cause == "a" * MAX_VALUE_CHARS


def test_braces_in_extracted_values_are_kept_literally() -> None:
    extract = {"name": {"patterns": [r"name=(?P<name>\S+)"], "default": "unknown"}}
    rules = rule_set(rule("demo.x", {"any": ["failed"]}, extract=extract, root_cause="got {name}"))
    assert diagnose(context("failed name={path}"), rules)[0].root_cause == "got {path}"


def test_evidence_lines_are_unique_and_capped() -> None:
    rules = rule_set(rule("demo.x", {"any": ["err"]}))
    text = "\n".join(["err same"] * 3 + [f"err {i}" for i in range(10)])
    evidence = diagnose(context(text), rules)[0].evidence
    assert evidence[0] == "err same"
    assert len(evidence) == len(set(evidence)) == 5
