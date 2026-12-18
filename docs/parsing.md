# Log parsing and reduction

`src/wtf/parsing/` turns raw command output into a `DiagnosticContext`: a
short text that keeps the lines needed to understand a failure, plus those
lines listed separately as evidence.

Try it on any log:

```sh
python -m wtf.parsing tests/fixtures/logs/many_warnings_one_error.log
```

## Parsers

| Parser | Used when | Recognises |
|--------|-----------|------------|
| `gcc_clang` | Any line matches its patterns | Compiler diagnostics with file, line and column; driver errors; GNU ld, gold, lld and macOS linker errors; `make`/`ninja` failure lines |
| `fallback` | Always, for lines the specific parser does not claim | Error and warning words, exception names, `npm ERR!`, `E:` |

The fallback is a heuristic. It ignores "0 errors", "failed: 0" and command
line flags such as `-Werror`, but it can still miss unusual wording or flag a
harmless line.

## Ranking

| Priority | Examples |
|----------|----------|
| Root cause | `fatal error: x.h: No such file or directory`, `undefined reference to`, `cannot find -lfoo` |
| Error | `src/a.c:12:5: error: ...` |
| Generic error | fallback matches, and consequences such as `make: *** Error 1`, `collect2: error: ld returned 1` |
| Warning | compiler and generic warnings |

Evidence lists the kept findings in this order (at most 10), with exact line
text after colour codes are removed.

## Reduction rules

* Colour codes and control characters are removed; for progress bars that
  redraw a line, only the last version is kept.
* Identical consecutive lines become one line plus
  `[previous line repeated N more times]`.
* Three or more consecutive lines that differ only in numbers keep their
  first and last line, with `[N similar lines omitted]` in between. Error and
  warning lines are never merged this way.
* Each finding keeps 2 lines before and after. The GCC/Clang parser also keeps
  include chains and "In function" lines before an error, and source
  snippets, carets and notes after it.
* Kept regions are chosen in this order until the budget (12 KiB by default)
  is full: errors by priority (at most 30), the last 3 lines of output, then
  up to 5 warnings (10 if there are no errors). The top finding is always kept.
* Gaps of 1 or 2 lines are shown instead of a marker, so small logs stay whole.
* Lines over 1000 characters keep their first 600 and last 200 characters.
* Omitted lines are always marked: `[... N lines omitted ...]`, and a final
  line reports any findings that did not fit.

`truncated` is true when the captured output was already cut by the runner,
or when an error line had to be left out. Dropped warnings alone do not set it.

## Fixtures

`tests/fixtures/logs/` holds synthetic logs (no real secrets) and
`manifest.json`, which names the root-cause line each must keep. Current
results:

| Log | Parser | Bytes in | Bytes out |
|-----|--------|----------|-----------|
| many_warnings_one_error.log | gcc_clang | 32698 | 2013 |
| npm_eresolve.log | fallback | 5490 | 469 |
| docker_build_failure.log | fallback | 1285 | 562 |
| other 7 small logs | mixed | under 450 | kept whole |

In every fixture the root-cause line is kept and listed as evidence.

## Known limitations

* Python tracebacks and Git output are handled by the fallback only, so for a
  traceback the `Traceback` line is ranked above the exception line. Dedicated
  parsers are the next step.
* The ordering between stdout and stderr is not known; each is reduced as
  given.
* Detection picks a parser for the whole log, not per section.
