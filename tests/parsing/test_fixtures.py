"""Evidence retention on the fixture corpus (tests/fixtures/logs/manifest.json).

The main rule: a smaller output that loses the root-cause line is a
regression.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from wtf.parsing import reduce_log

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"
MANIFEST: dict[str, Any] = {
    name: spec
    for name, spec in json.loads((LOGS / "manifest.json").read_text("utf-8")).items()
    if not name.startswith("_")
}


def test_every_fixture_is_in_the_manifest() -> None:
    assert {p.name for p in LOGS.glob("*.log")} == set(MANIFEST)


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_fixture(name: str) -> None:
    spec = MANIFEST[name]
    raw = (LOGS / name).read_bytes()
    context = reduce_log(raw.decode("utf-8"), reference=name)

    assert context.parser_name == spec["parser"]
    assert context.original_reference == name
    assert context.original_bytes == len(raw)
    assert context.reduced_bytes == len(context.reduced_text.encode("utf-8"))
    assert not context.truncated

    root = spec["root_cause"]
    if root is None:
        assert context.evidence_lines == ()
    else:
        assert root in context.evidence_lines
        assert root in context.reduced_text.splitlines()
        if spec.get("first_evidence"):
            assert context.evidence_lines[0] == root

    for line in spec.get("evidence_contains", []):
        assert line in context.evidence_lines, line
    for text in spec.get("reduced_contains", []):
        assert text in context.reduced_text, text
    for text in spec.get("reduced_excludes", []):
        assert text not in context.reduced_text, text
    for line in spec.get("not_evidence", []):
        assert line not in context.evidence_lines, line
    if "min_reduction_ratio" in spec:
        assert 1 - context.reduced_bytes / context.original_bytes >= spec["min_reduction_ratio"]


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_reduction_is_deterministic(name: str) -> None:
    text = (LOGS / name).read_text("utf-8")
    assert reduce_log(text) == reduce_log(text)
