"""Redaction recall and false positives on the synthetic corpus.

Rules were tuned while building this corpus, so these numbers show that
known cases keep working; they are not an independent accuracy benchmark.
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


def test_corpus_metrics(capsys: pytest.CaptureFixture[str]) -> None:
    """Report recall and false positives; fail if either regresses."""
    secrets_total = secrets_caught = 0
    for case in POSITIVE:
        text, secrets = render(case["id"], case["template"], case["secrets"])
        redacted = redactor.redact(text).text
        secrets_total += len(secrets)
        secrets_caught += sum(value not in redacted for value in secrets.values())
    false_positives = sum(redactor.redact(text).text != text for text in NEGATIVE)

    recall = secrets_caught / secrets_total
    with capsys.disabled():
        print(
            f"\n[redaction corpus] recall {secrets_caught}/{secrets_total} = {recall:.2f}; "
            f"false positives {false_positives}/{len(NEGATIVE)} harmless lines"
        )
    assert recall == 1.0
    assert false_positives == 0
