"""Diagnostic rule format, version 1: loading and validation.

A rule file is JSON:

    {
      "format_version": 1,
      "rules": [
        {
          "id": "compiler.missing_header",
          "category": "compiler",
          "title": "Missing header file",
          "match": {"any": ["fatal error: .+: No such file or directory"]},
          "extract": {
            "header": {
              "patterns": ["fatal error: (?P<header>[^:]+): No such file"],
              "default": "a header"
            }
          },
          "root_cause": "The compiler could not find {header}.",
          "next_step": "Check that the package providing {header} is installed.",
          "verification": "Rerun the original build.",
          "command": ["git", "status"],
          "limitations": ["..."]
        }
      ]
    }

Everything is validated when the file is loaded, so a broken rule fails at
startup with the path of the problem instead of misbehaving later:

* unknown fields, missing fields and wrong types are rejected;
* ids are unique and look like `family.name`;
* every pattern compiles and does not match every line;
* a rule matches on at least one `all` or `any` pattern;
* every extract pattern defines the named group it extracts;
* templates only use `{name}` placeholders that the rule extracts, and every
  extracted value is used.

Patterns are case-insensitive. `command` is optional and is used exactly as
written: extracted values come from the output of another program, so they are
never placed into a command.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass
from importlib import resources

from wtf.core.errors import SchemaError
from wtf.core.schema import ObjectReader, parse_json

SUPPORTED_FORMAT_VERSION = 1
BUILTIN_RULES_RESOURCE = "builtin_rules.json"

_RULE_ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")


@dataclass(frozen=True, slots=True)
class Extractor:
    """Pulls one value, such as a port or module name, out of matched lines."""

    name: str
    patterns: tuple[re.Pattern[str], ...]
    # Used in templates when no pattern finds the value.
    default: str
    # Also search lines the rule did not match, after the ones it did.
    anywhere: bool


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    category: str
    title: str
    # Each `all` pattern must match some line; at least one `any` pattern must
    # match (when there are any); no `none` pattern may match.
    match_all: tuple[re.Pattern[str], ...]
    match_any: tuple[re.Pattern[str], ...]
    match_none: tuple[re.Pattern[str], ...]
    extractors: tuple[Extractor, ...]
    root_cause: str
    next_step: str
    verification: str
    # A fixed command that helps, offered by `wtf run --fix`. Often empty.
    command: tuple[str, ...]
    limitations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RuleSet:
    format_version: int
    # In file order, which breaks ties when several rules match equally well.
    rules: tuple[Rule, ...]


def _compile(pattern: str, path: str) -> re.Pattern[str]:
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise SchemaError(path, f"invalid regular expression: {exc.msg}") from None
    if compiled.search(""):
        raise SchemaError(path, "pattern matches every line")
    return compiled


def _patterns(reader: ObjectReader, key: str, path: str) -> tuple[re.Pattern[str], ...]:
    return tuple(
        _compile(pattern, f"{path}.{key}[{i}]")
        for i, pattern in enumerate(reader.texts(key, required=False))
    )


def _check_template(template: str, allowed: set[str], path: str) -> set[str]:
    """Validate one template and return the placeholders it uses."""
    if not template.strip():
        raise SchemaError(path, "must not be empty")
    try:
        fields = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise SchemaError(path, f"invalid template: {exc}") from None
    for _, name, spec, conversion in fields:
        if name is None:
            continue
        if spec or conversion:
            raise SchemaError(path, f"placeholder {{{name}}} must not use formatting options")
        if name not in allowed:
            raise SchemaError(path, f"placeholder {{{name}}} is not extracted by this rule")
    return {name for _, name, _, _ in fields if name is not None}


def _extractor(name: str, data: object, path: str) -> Extractor:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise SchemaError(path, "extract names must be lowercase identifiers")
    reader = ObjectReader(data, path)
    patterns = _patterns(reader, "patterns", path)
    default = reader.text("default")
    anywhere = reader.flag("anywhere", default=False)
    reader.finish()
    if not patterns:
        raise SchemaError(f"{path}.patterns", "at least one pattern is required")
    for i, pattern in enumerate(patterns):
        if name not in pattern.groupindex:
            raise SchemaError(
                f"{path}.patterns[{i}]", f"pattern must define the group (?P<{name}>...)"
            )
    if not default.strip():
        raise SchemaError(f"{path}.default", "must not be empty")
    return Extractor(name, patterns, default, anywhere)


def _rule(data: object, path: str) -> Rule:
    reader = ObjectReader(data, path)
    rule_id = reader.text("id")
    if not _RULE_ID.fullmatch(rule_id):
        raise SchemaError(f"{path}.id", "must look like family.name in lowercase")
    category = reader.text("category")
    title = reader.text("title")
    for key, value in (("category", category), ("title", title)):
        if not value.strip():
            raise SchemaError(f"{path}.{key}", "must not be empty")

    match_path = f"{path}.match"
    match = reader.child("match")
    match_all = _patterns(match, "all", match_path)
    match_any = _patterns(match, "any", match_path)
    match_none = _patterns(match, "none", match_path)
    match.finish()
    if not match_all and not match_any:
        raise SchemaError(match_path, "needs at least one 'all' or 'any' pattern")

    extractors = tuple(_extractor(name, raw, sub) for name, raw, sub in reader.entries("extract"))
    names = {extractor.name for extractor in extractors}

    templates = {
        "root_cause": reader.text("root_cause"),
        "next_step": reader.text("next_step"),
        "verification": reader.text("verification"),
    }
    used: set[str] = set()
    for key, template in templates.items():
        used |= _check_template(template, names, f"{path}.{key}")
    if unused := sorted(names - used):
        raise SchemaError(f"{path}.extract.{unused[0]}", "not used by any template")
    command = reader.texts("command", required=False)
    limitations = reader.texts("limitations", required=False)
    for i, limitation in enumerate(limitations):
        if not limitation.strip():
            raise SchemaError(f"{path}.limitations[{i}]", "must not be empty")
    reader.finish()

    return Rule(
        id=rule_id,
        category=category,
        title=title,
        match_all=match_all,
        match_any=match_any,
        match_none=match_none,
        extractors=extractors,
        root_cause=templates["root_cause"],
        next_step=templates["next_step"],
        verification=templates["verification"],
        command=command,
        limitations=limitations,
    )


def load_rules(text: str, source: str = "rules") -> RuleSet:
    """Parse and validate a rule file. Raises SchemaError naming the bad field."""
    reader = ObjectReader(parse_json(text, source), source)
    version = reader.integer("format_version")
    if version != SUPPORTED_FORMAT_VERSION:
        raise SchemaError(
            f"{source}.format_version",
            f"unsupported version {version} (this build reads version {SUPPORTED_FORMAT_VERSION})",
        )
    rules = tuple(_rule(data, path) for data, path in reader.items("rules"))
    reader.finish()
    if not rules:
        raise SchemaError(f"{source}.rules", "must contain at least one rule")
    seen: set[str] = set()
    for i, rule in enumerate(rules):
        if rule.id in seen:
            raise SchemaError(f"{source}.rules[{i}].id", f"duplicate rule id {rule.id}")
        seen.add(rule.id)
    return RuleSet(version, rules)


def load_builtin_rules() -> RuleSet:
    """The rule catalogue shipped with WTF."""
    text = resources.files("wtf.diagnosis").joinpath(BUILTIN_RULES_RESOURCE).read_text("utf-8")
    return load_rules(text, BUILTIN_RULES_RESOURCE)
