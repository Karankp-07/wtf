"""Rule file validation: every mistake fails at load time with the field's path."""

import copy
import json
from typing import Any

import pytest

from wtf.core.errors import SchemaError
from wtf.diagnosis.rules import load_builtin_rules, load_rules

VALID_RULE: dict[str, Any] = {
    "id": "demo.disk_full",
    "category": "filesystem",
    "title": "Disk full",
    "match": {"any": ["No space left on device"]},
    "extract": {
        "path": {"patterns": [r"write (?P<path>/\S+)"], "default": "a file"},
    },
    "root_cause": "The disk holding {path} is full.",
    "next_step": "Free space on the disk holding {path}.",
    "verification": "Rerun the command.",
}


def rules_json(*rules: dict[str, Any], version: object = 1) -> str:
    return json.dumps({"format_version": version, "rules": list(rules)})


def with_change(path: str, value: object) -> dict[str, Any]:
    """VALID_RULE with one field (dotted path) replaced, or removed when value is ..."""
    rule = copy.deepcopy(VALID_RULE)
    *parents, last = path.split(".")
    target = rule
    for key in parents:
        target = target[key]
    if value is ...:
        del target[last]
    else:
        target[last] = value
    return rule


def test_builtin_rules_load() -> None:
    rule_set = load_builtin_rules()
    assert rule_set.format_version == 1
    assert len(rule_set.rules) == len({rule.id for rule in rule_set.rules}) >= 10


def test_valid_rule_loads() -> None:
    (rule,) = load_rules(rules_json(VALID_RULE)).rules
    assert rule.id == "demo.disk_full"
    assert rule.match_any[0].search("no space left on device")  # case-insensitive
    assert rule.extractors[0].default == "a file"
    assert rule.limitations == ()


@pytest.mark.parametrize(
    ("rule", "path", "problem"),
    [
        (with_change("id", "DiskFull"), "rules.rules[0].id", "family.name"),
        (with_change("title", " "), "rules.rules[0].title", "must not be empty"),
        (with_change("surprise", 1), "rules.rules[0]", "unknown field"),
        (with_change("root_cause", ...), "rules.rules[0].root_cause", "missing required field"),
        (with_change("match", {}), "rules.rules[0].match", "at least one 'all' or 'any'"),
        (
            with_change("match", {"none": ["x"]}),
            "rules.rules[0].match",
            "at least one 'all' or 'any'",
        ),
        (
            with_change("match.any", ["("]),
            "rules.rules[0].match.any[0]",
            "invalid regular expression",
        ),
        (with_change("id", "demo.disk_full\n"), "rules.rules[0].id", "family.name"),
        (with_change("match.any", [""]), "rules.rules[0].match.any[0]", "matches every line"),
        (with_change("match.any", [".*"]), "rules.rules[0].match.any[0]", "matches every line"),
        (
            with_change("extract.unused", {"patterns": ["(?P<unused>x)"], "default": "y"}),
            "rules.rules[0].extract.unused",
            "not used by any template",
        ),
        (with_change("limitations", [""]), "rules.rules[0].limitations[0]", "must not be empty"),
        (with_change("match.sometimes", ["x"]), "rules.rules[0].match", "unknown field"),
        (
            with_change("extract.path.patterns", ["write (/\\S+)"]),
            "rules.rules[0].extract.path.patterns[0]",
            "(?P<path>...)",
        ),
        (
            with_change("extract.path.patterns", []),
            "rules.rules[0].extract.path.patterns",
            "at least one",
        ),
        (
            with_change("extract.path.default", ""),
            "rules.rules[0].extract.path.default",
            "must not be empty",
        ),
        (with_change("root_cause", "Full: {disk}"), "rules.rules[0].root_cause", "{disk}"),
        (
            with_change("root_cause", "Full: {path!r}"),
            "rules.rules[0].root_cause",
            "formatting options",
        ),
        (with_change("root_cause", "Full: {path"), "rules.rules[0].root_cause", "invalid template"),
        (with_change("limitations", "one"), "rules.rules[0].limitations", "list of strings"),
    ],
)
def test_invalid_rule_is_rejected_with_path(rule: dict[str, Any], path: str, problem: str) -> None:
    with pytest.raises(SchemaError) as info:
        load_rules(rules_json(rule))
    assert info.value.path == path
    assert problem in info.value.problem


def test_duplicate_ids_are_rejected() -> None:
    with pytest.raises(SchemaError, match=r"duplicate rule id demo\.disk_full") as info:
        load_rules(rules_json(VALID_RULE, VALID_RULE))
    assert info.value.path == "rules.rules[1].id"


def test_unsupported_format_version() -> None:
    with pytest.raises(SchemaError, match="unsupported version 2"):
        load_rules(rules_json(VALID_RULE, version=2))


def test_empty_rule_list() -> None:
    with pytest.raises(SchemaError, match="at least one rule"):
        load_rules(rules_json())


def test_invalid_json() -> None:
    with pytest.raises(SchemaError, match="invalid JSON"):
        load_rules("{not json", "custom.json")
