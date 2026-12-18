# Error handling and data contracts

## Error policy

WTF uses exceptions, defined in `src/wtf/core/errors.py`.

| Exception | Raised when | Exit code |
|-----------|-------------|-----------|
| `WtfError` | Base class for every expected failure | its `exit_code` |
| `ValidationError` | A core object is built with values that break its rules | 70 |
| `SchemaError` | Serialized data (JSON, rules, model output) is malformed | 65 |

* Expected failures raise a `WtfError` subclass. The CLI prints its message and
  returns its exit code.
* Any other exception is a bug. The CLI prints only the exception type and
  returns 70. No traceback, no message, because a message could contain data.
* Error messages describe what failed (a field path, a file name), never the
  data itself. `parse_json` reports line and column, not the bad text.

## Core types

Defined in `src/wtf/core/models.py`, following Section 7 of the build guide.
All are frozen dataclasses: once built they cannot change, and their rules are
checked when they are created.

| Type | Rules enforced |
|------|----------------|
| `ExecutionRecord` | `started_at` has a timezone; `duration_ms` and byte counts are not negative |
| `DiagnosticContext` | byte counts not negative; `parser_name` set |
| `Remediation` | risk defaults to `unknown`; only `read_only` may skip approval |
| `Diagnosis` | category and root cause set; rule diagnoses carry a `rule_id`; `confidence_estimate` is within 0 to 1 |

`confidence_estimate` is an estimate, not a calibrated probability.

`ExecutionRecord` holds raw output and is never redacted by itself. Redaction
(M4) must run before data reaches a model or disk.

## JSON format

`src/wtf/core/serialization.py` converts each type to and from plain dicts.
Enum values are lowercase strings (`read_only`, `local_llm`, `not_run`) and
are part of the contract. Timestamps are ISO 8601 with a timezone.

Reading is strict, because the same code will check untrusted input:

* unknown fields, missing required fields, wrong types, and invalid enum
  values are rejected with a `SchemaError` naming the field path, for example
  `diagnosis.remediation.risk`;
* `true` is not accepted where a number is expected;
* a remediation that claims a risky command needs no approval is rejected.
