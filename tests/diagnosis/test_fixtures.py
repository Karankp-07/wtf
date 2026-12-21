"""Rule diagnosis on the fixture logs (expectations in tests/fixtures/logs/manifest.json)."""

import json
from pathlib import Path
from typing import Any

import pytest

from wtf.diagnosis import diagnose, load_builtin_rules
from wtf.parsing import reduce_log

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"
MANIFEST: dict[str, Any] = {
    name: spec
    for name, spec in json.loads((LOGS / "manifest.json").read_text("utf-8")).items()
    if not name.startswith("_")
}
RULES = load_builtin_rules()


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_fixture_diagnosis(name: str) -> None:
    spec = MANIFEST[name]
    context = reduce_log((LOGS / name).read_text("utf-8")).context
    diagnoses = diagnose(context, RULES)
    if spec["rule"] is None:
        assert diagnoses == ()
        return
    best = diagnoses[0]
    assert best.rule_id == spec["rule"]
    assert spec["rule_mentions"] in best.root_cause
    assert set(best.evidence) <= set(context.reduced_text.splitlines())
