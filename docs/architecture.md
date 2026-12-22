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
recognises. Terminal codes are removed before both, because a colour code inside
a secret would hide it. See [security.md](security.md#redaction).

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

## Parsing and reduction

`src/wtf/parsing/` turns raw command output into a `DiagnosticContext`: a
short text that keeps the lines needed to understand a failure, plus those
lines listed separately as evidence.

Try it on any log with `wtf diagnose --input FILE`; `wtf explain --last` then
shows the full reduced output.

### Parsers

| Parser | Used when | Recognises |
|--------|-----------|------------|
| `gcc_clang` | Most matching lines | Compiler diagnostics with file, line and column; driver errors; GNU ld, gold, lld and macOS linker errors; `make`/`ninja` failure lines |
| `python` | Most matching lines | Exception lines ending a traceback (including chained ones), pytest `E   ...` lines, `warnings` module output |
| `git` | Most matching lines | Rejected pushes, merge conflicts, SSH permission errors, `fatal:` messages, known `error:` messages |
| `fallback` | Always, for lines the chosen parser does not claim | Error and warning words, exception names, `npm ERR!`, `E:` |

One specific parser is chosen per log: the one that matches the most lines
(on a tie, the order above). The Git parser only claims lines that are
clearly from Git, so other tools' `error:` lines (cargo, for example) stay
with the fallback.

The fallback is a heuristic. It ignores "0 errors", "failed: 0" and command
line flags such as `-Werror`, but it can still miss unusual wording or flag a
harmless line.

### Ranking

| Priority | Examples |
|----------|----------|
| Root cause | `fatal error: x.h: No such file or directory`, `undefined reference to`, `cannot find -lfoo`, `KeyError: 'x'`, `! [rejected]`, `CONFLICT (content): ...` |
| Error | `src/a.c:12:5: error: ...` |
| Generic error | fallback matches, and consequences such as `make: *** Error 1`, `collect2: error: ld returned 1`, `error: failed to push some refs` |
| Warning | compiler and generic warnings |

Evidence lists the kept findings in this order (at most 10), with exact line
text after colour codes are removed.

### Reduction rules

* Colour codes and control characters are removed; for progress bars that
  redraw a line, only the last version is kept.
* Identical consecutive lines become one line plus
  `[previous line repeated N more times]`.
* Three or more consecutive lines that differ only in numbers keep their
  first and last line, with `[N similar lines omitted]` in between. Error and
  warning lines are never merged this way.
* Each finding keeps 2 lines before and after, and each parser can extend
  that (up to 10 lines each way):
  * GCC/Clang: include chains and "In function" lines before an error;
    source snippets, carets and notes after it.
  * Python: the traceback before an exception line (header, frames, source
    lines, carets), so the innermost frames are kept; pytest `E` lines after.
  * Git: `To`/`From`/`Auto-merging` lines before; `hint:`, file lists and
    "Please ..." advice after.
* Kept regions are chosen in this order until the budget (12 KiB by default)
  is full: errors by priority (at most 30), the last 3 lines of output, then
  up to 5 warnings (10 if there are no errors). The top finding is always kept.
* Gaps of 1 or 2 lines are shown instead of a marker, so small logs stay whole.
* Lines over 1000 characters keep their first 600 and last 200 characters.
* Omitted lines are always marked: `[... N lines omitted ...]`, and a final
  line reports any findings that did not fit.

`truncated` is true when the captured output was already cut by the runner,
or when an error line had to be left out. Dropped warnings alone do not set it.

### Fixtures

`tests/fixtures/logs/` holds synthetic logs (no real secrets) and
`manifest.json`, which states for each log the parser expected, the root-cause
line that must be kept and listed as evidence (and ranked first, where that
matters), other lines that must survive, and for large logs a minimum
reduction ratio. A fixture that breaks any of these fails the test suite.

### Known limitations

* Python exception lines carry no file location; the frame above them is
  kept as context instead.
* Exceptions whose class name does not end in Error, Exception, Exit,
  Interrupt, Fault or Failure (for example `StopIteration`) are not recognised.
* The ordering between stdout and stderr is not known; each is reduced as
  given.
* Detection picks a parser for the whole log, not per section.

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
