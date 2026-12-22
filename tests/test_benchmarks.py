"""The benchmark cases stay well formed, and a solved case cannot break again.

KNOWN_MISSES lists the cases WTF gets wrong. A new miss is a regression. A case
that starts to work must leave the list, and docs/benchmarks.md needs new
numbers.
"""

import re

import pytest

from benchmarks.run import SETS, load_cases, measure_diagnosis, measure_redaction
from wtf.diagnosis import load_builtin_rules

KNOWN_MISSES: dict[int, set[str]] = {
    1: {
        "docker_classic_bundle",
        "null_pytest_mentions_port",
        "null_tsc_after_harmless_notfound",
        "py_django_psycopg",
        "undef_macos_arm64",
    },
    2: {
        "aws_configure_set",
        "bun_no_version_matching",
        "cargo_target_owned_by_root",
        "discord_bot_login",
        "dso_missing_pthread",
        "env_shebang_node",
        "flask_dev_server_port",
        "git_push_porcelain",
        "htpasswd_batch",
        "interactive_password_echo",
        "java_access_denied",
        "lambda_import_module_error",
        "mold_library_not_found",
        "mold_undefined_long",
        "negative_18",
        "negative_19",
        "negative_22",
        "negative_9",
        "null_make_separator",
        "odbc_braced_pwd",
        "phoenix_ranch_eaddrinuse",
        "podman_make_dist",
        "powershell_securestring",
        "redis_server_socket",
        "terraform_plan_sensitive_diff",
        "uv_pip_no_version",
        "yarn1_no_versions",
    },
}


@pytest.mark.parametrize("number", SETS)
def test_no_case_got_worse(number: int) -> None:
    misses = measure_diagnosis(number).misses | measure_redaction(number).misses
    assert set(misses) == KNOWN_MISSES[number]


@pytest.mark.parametrize("number", SETS)
def test_failure_cases_are_well_formed(number: int) -> None:
    cases = load_cases("failures", number)["cases"]
    rule_ids = {rule.id for rule in load_builtin_rules().rules}
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        assert case["rule"] is None or case["rule"] in rule_ids, case["id"]
        assert case["root_cause"] in case["output"], case["id"]
        assert (case["mentions"] or "") in "\n".join(case["output"]), case["id"]


@pytest.mark.parametrize("number", SETS)
def test_redaction_cases_are_well_formed(number: int) -> None:
    cases = load_cases("redaction", number)["positive"]
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        names = set(re.findall(r"\{\{(\w+)\}\}", case["template"]))
        assert names == set(case["secrets"]), case["id"]
