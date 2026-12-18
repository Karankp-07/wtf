"""Deterministic fake secrets for tests.

The repository never contains secret-shaped strings: fixtures hold templates
such as {{token}} plus a description (prefix, alphabet, length), and the
values are generated here when the tests run. This keeps secret scanners
quiet and makes it impossible to commit a real secret by accident.
"""

from __future__ import annotations

import random
import re
import string
from typing import Any

ALPHABETS = {
    "alnum": string.ascii_letters + string.digits,
    "alnum_": string.ascii_letters + string.digits + "_",
    "base64": string.ascii_letters + string.digits + "+/",
    "base64url": string.ascii_letters + string.digits + "-_",
    "upper_digit": string.ascii_uppercase + string.digits,
    "lower": string.ascii_lowercase,
}

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def fake_secret(seed: str, *, length: int, chars: str = "alnum", prefix: str = "") -> str:
    """A random-looking value, the same every run for the same seed.

    When the alphabet allows it, the value contains at least one uppercase
    letter, one lowercase letter and one digit, like real tokens do.
    """
    rng = random.Random(seed)
    alphabet = ALPHABETS[chars]
    body = [rng.choice(alphabet) for _ in range(length)]
    required = [
        group
        for group in (string.ascii_uppercase, string.ascii_lowercase, string.digits)
        if any(c in alphabet for c in group)
    ]
    if length >= len(required):
        for i, group in enumerate(required):
            body[i] = rng.choice(group)
        rng.shuffle(body)
    return prefix + "".join(body)


def render(case_id: str, template: str, secrets: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """Fill a template's {{name}} placeholders with generated secrets."""
    values = {name: fake_secret(f"{case_id}:{name}", **spec) for name, spec in secrets.items()}
    text = _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)
    return text, values
