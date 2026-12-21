"""Strict reading of JSON data: saved records, rule files and model output.

ObjectReader reads typed fields from one JSON object:

* unknown fields are rejected (call finish() after reading),
* missing required fields are rejected,
* wrong types are rejected (including `true` where a number is expected),
* invalid enum values are rejected.

Every problem raises SchemaError with the path of the offending field, such as
`builtin_rules.json.rules[3].match.any[0]`. Messages describe the problem, never the data, because
the data may contain secrets.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import Enum
from typing import TypeVar

from wtf.core.errors import SchemaError

E = TypeVar("E", bound=Enum)
T = TypeVar("T")

_MISSING = object()


class ObjectReader:
    """Reads typed fields from one JSON object and tracks which were used."""

    def __init__(self, data: object, path: str) -> None:
        if not isinstance(data, Mapping):
            raise SchemaError(path, "expected an object")
        self._data: Mapping[str, object] = data
        self._path = path
        self._used: set[str] = set()

    def _get(self, key: str, required: bool) -> object:
        self._used.add(key)
        value = self._data.get(key, _MISSING)
        if value is _MISSING and required:
            raise SchemaError(self._sub(key), "missing required field")
        return value

    def _sub(self, key: str) -> str:
        return f"{self._path}.{key}"

    def text(self, key: str, default: str | None = None) -> str:
        value = self._get(key, required=default is None)
        if value is _MISSING:
            assert default is not None
            return default
        if not isinstance(value, str):
            raise SchemaError(self._sub(key), "expected a string")
        return value

    def optional_text(self, key: str) -> str | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if not isinstance(value, str):
            raise SchemaError(self._sub(key), "expected a string or null")
        return value

    def flag(self, key: str, default: bool) -> bool:
        value = self._get(key, required=False)
        if value is _MISSING:
            return default
        if not isinstance(value, bool):
            raise SchemaError(self._sub(key), "expected true or false")
        return value

    def integer(self, key: str, default: int | None = None) -> int:
        value = self._get(key, required=default is None)
        if value is _MISSING:
            assert default is not None
            return default
        # bool is a subclass of int in Python; `true` is not a valid number here.
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(self._sub(key), "expected an integer")
        return value

    def optional_integer(self, key: str) -> int | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise SchemaError(self._sub(key), "expected an integer or null")
        return value

    def optional_number(self, key: str) -> float | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SchemaError(self._sub(key), "expected a number or null")
        try:
            number = float(value)
        except OverflowError:  # an integer too large for a float
            number = math.inf
        if not math.isfinite(number):
            raise SchemaError(self._sub(key), "expected a finite number")
        return number

    def texts(self, key: str, required: bool = True) -> tuple[str, ...]:
        value = self._get(key, required=required)
        if value is _MISSING:
            return ()
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise SchemaError(self._sub(key), "expected a list of strings")
        return tuple(value)

    def enum(self, key: str, enum_type: type[E], default: E) -> E:
        value = self._get(key, required=False)
        if value is _MISSING:
            return default
        try:
            return enum_type(value)
        except ValueError:
            allowed = ", ".join(str(m.value) for m in enum_type)
            raise SchemaError(self._sub(key), f"expected one of: {allowed}") from None

    def timestamp(self, key: str) -> datetime:
        raw = self.text(key)
        try:
            value = datetime.fromisoformat(raw)
        except ValueError:
            raise SchemaError(self._sub(key), "expected an ISO 8601 timestamp") from None
        if value.tzinfo is None:
            raise SchemaError(self._sub(key), "timestamp must include a timezone")
        return value

    def optional_object(self, key: str, parse: Callable[[object, str], T]) -> T | None:
        value = self._get(key, required=False)
        if value is _MISSING or value is None:
            return None
        return parse(value, self._sub(key))

    def finish(self) -> None:
        """Reject any field that was not read."""
        unknown = sorted(set(self._data) - self._used)
        if unknown:
            raise SchemaError(self._path, f"unknown field(s): {', '.join(unknown)}")

    def child(self, key: str) -> ObjectReader:
        """A reader for a required nested object."""
        return ObjectReader(*self.required(key))

    def required(self, key: str) -> tuple[object, str]:
        """A required raw value and its path, for the caller to read."""
        return self._get(key, required=True), self._sub(key)

    def section(self, key: str) -> ObjectReader:
        """A reader for an optional nested object; a missing one reads as empty."""
        value = self._get(key, required=False)
        return ObjectReader({} if value is _MISSING else value, self._sub(key))

    def items(self, key: str) -> list[tuple[object, str]]:
        """A required list, as (raw item, path) pairs for the caller to read."""
        value = self._get(key, required=True)
        if not isinstance(value, list):
            raise SchemaError(self._sub(key), "expected a list")
        return [(item, f"{self._sub(key)}[{i}]") for i, item in enumerate(value)]

    def entries(self, key: str) -> list[tuple[str, object, str]]:
        """An optional object used as a map, as (name, raw value, path) triples."""
        value = self._get(key, required=False)
        if value is _MISSING:
            return []
        if not isinstance(value, Mapping):
            raise SchemaError(self._sub(key), "expected an object")
        return [(name, item, f"{self._sub(key)}.{name}") for name, item in value.items()]


def parse_json(text: str, path: str = "$") -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        # Report position only; the text itself may contain secrets.
        raise SchemaError(path, f"invalid JSON at line {exc.lineno}, column {exc.colno}") from None
    except (ValueError, RecursionError):  # numbers or nesting beyond what Python accepts
        raise SchemaError(path, "JSON is too large or too deeply nested") from None
