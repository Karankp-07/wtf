# Architecture

## Pipeline

The flow for a failed command:

```
capture    run the command, keep bounded stdout and stderr
privacy    redact likely secrets in the raw output
parsing    reduce the output to evidence
diagnosis  match rules; optionally ask a local model
safety     classify the risk of a proposed fix
remediate  run an approved fix, then verify the original check
```

The last two steps only happen with `wtf run --fix`; see
[remediation.md](remediation.md).

stdout is analysed first and stderr after it. The two are captured separately,
so the order in which their lines were interleaved is not known.

Redaction runs before reduction, not after: reduction shortens very long
lines and could cut a secret in half, leaving a fragment no detector
recognises. Terminal codes are removed before both. See [privacy.md](privacy.md).

## Packages

| Package | Responsibility | May depend on |
|---------|----------------|---------------|
| `wtf.core` | Data contracts, exit codes, errors | standard library only |
| `wtf.capture` | Starting processes and capturing output; the only package that runs commands | `wtf.core` |
| `wtf.parsing` | Turning output into a `DiagnosticContext` | `wtf.core` |
| `wtf.privacy` | Redacting likely secrets | `wtf.core` |
| `wtf.diagnosis` | Loading rules and matching them against a `DiagnosticContext` | `wtf.core` |
| `wtf.llm` | Asking a local model and validating its answer | `wtf.core`, `wtf.parsing` |
| `wtf.safety` | Classifying commands and deciding what may run | `wtf.core` |
| `wtf.remediation` | Running an approved fix and verifying it | `wtf.core`, `wtf.capture`, `wtf.privacy`, `wtf.safety` |
| `wtf.config`, `wtf.paths` | Settings and file locations | `wtf.core`, `wtf.capture`, `wtf.llm` |
| `wtf.report`, `wtf.history` | The result of an analysis: rendering, JSON; saving the last report and command | `wtf.core`, `wtf.privacy`, `wtf.remediation` |
| `wtf.pipeline` | Running the steps in order: redact, reduce, diagnose | the packages above |
| `wtf.cli`, `wtf.commands` | Parsing arguments; connecting the packages and printing results | all of the above |

## Error policy

WTF uses exceptions, defined in `src/wtf/core/errors.py`.

| Exception | Raised when | Exit code |
|-----------|-------------|-----------|
| `WtfError` | Base class for every expected failure | its `exit_code` |
| `ValidationError` | A core object is built with values that break its rules | 70 |
| `MissingInputError` | Something the user asked for does not exist | 66 |
| `ModelError` | The local model is unavailable or gave no usable answer; reported, never fatal | not used |
| `SchemaError` | Serialized data (JSON, rules, model output) is malformed | 65 |

* Expected failures raise a `WtfError` subclass. The CLI prints its message and
  returns its exit code.
* Any other exception is a bug. The CLI prints only the exception type and
  returns 70. No traceback, no message, because a message could contain data.
* Error messages describe what failed (a field path, a file name), never the
  data itself. `parse_json` reports line and column, not the bad text.

## Core types

Defined in `src/wtf/core/models.py`.
All are frozen dataclasses: once built they cannot change, and their rules are
checked when they are created.

| Type | Rules enforced |
|------|----------------|
| `ExecutionRecord` | `started_at` has a timezone; `duration_ms` and byte counts are not negative |
| `DiagnosticContext` | byte counts not negative; `parser_name` set |
| `Remediation` | risk defaults to `unknown`; only `read_only` may skip approval |
| `Diagnosis` | category and root cause set; rule diagnoses carry a `rule_id`; `confidence_estimate` is within 0 to 1 |

`confidence_estimate` is an estimate, not a calibrated probability.

`ExecutionRecord` holds raw output and stays in memory. Only the redacted
report built from it is printed, saved, or passed on.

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
