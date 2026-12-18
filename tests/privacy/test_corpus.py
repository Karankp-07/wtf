"""Redaction on the synthetic corpus: every secret is caught, nothing harmless changes.

Rules were tuned while building this corpus, so passing shows that known cases
keep working; it is not an independent accuracy benchmark.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.privacy.synthetic import render
from wtf.privacy import Redactor

CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "secrets" / "cases.json").read_text("utf-8")
)
POSITIVE: list[dict[str, Any]] = CASES["positive"]
NEGATIVE: list[str] = CASES["negative"]
redactor = Redactor()


@pytest.mark.parametrize("case", POSITIVE, ids=[c["id"] for c in POSITIVE])
def test_secret_is_redacted(case: dict[str, Any]) -> None:
    text, secrets = render(case["id"], case["template"], case["secrets"])
    result = redactor.redact(text)
    for name, value in secrets.items():
        assert value not in result.text, f"secret {name!r} leaked"
    assert f"[REDACTED_{case['label']}]" in result.text
    for kept in case.get("keep", []):
        assert kept in result.text, f"context lost: {kept!r}"


@pytest.mark.parametrize("text", NEGATIVE)
def test_harmless_text_is_unchanged(text: str) -> None:
    result = redactor.redact(text)
    assert result.text == text
    assert result.findings == ()
