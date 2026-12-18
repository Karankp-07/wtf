# Roadmap and commit stages

Work follows the milestone order in Section 15 of the build guide. Each
milestone is one commit (or a short series of commits on a branch). A
milestone is done only when its tests pass, the behaviour is documented, and
a reproducible demo exists.

Before each commit:

```sh
ruff check . && ruff format --check .
mypy
pytest
```

| Stage | Milestone | Commit message | Done when |
|-------|-----------|----------------|-----------|
| 0 | M0 Project skeleton | `M0: Python package skeleton, CLI commands, tests, CI` | `wtf --help`, `wtf --version`, lint, types and tests green |
| 1 | M1 Core types | `M1: core data contracts as typed dataclasses` | `ExecutionRecord`, `DiagnosticContext`, `Diagnosis`, `Remediation` and enums defined, JSON round-trip tests |
| 2 | M2 Subprocess runner | `M2: argv-based subprocess runner with bounded capture` | Exit codes preserved, no deadlock on large stdout+stderr, truncation marked, timeout and Ctrl-C tests pass |
| 3 | M3 Log parsing and reduction | `M3: unknown-text fallback and GCC/Clang parser` | Evidence lines kept, repeated noise collapsed, fixture tests pass |
| 4 | M4 Redaction | `M4: layered secret redaction with typed placeholders` | Synthetic secret corpus passes, false-positive cases tested |
| 5 | M5 Rule engine | `M5: versioned rule format, loader, initial catalogue` | Rules validated at startup, deterministic match tests, `wtf rules list` works |
| 6 | M6 Diagnostic orchestration | `M6: end-to-end capture, parse, redact, diagnose` | `wtf run` and `wtf diagnose --input` produce a report and `--json` output (first MVP) |
| 7 | M7 Ollama fallback | `M7: optional local LLM client with schema validation` | Fake HTTP server tests, unavailable/timeout/bad JSON handled, `wtf doctor` reports status |
| 8 | M8 Risk analysis and approval | `M8: conservative command classifier and policy` | Unknown syntax denied, explicit approval flow, audit-safe record |
| 9 | M9 Remediation and verification | `M9: approved execution and verification outcomes` | Passed / Failed / Inconclusive / NotRun reported honestly |
| 10 | M10 Shell metadata hooks | `M10: bash metadata hook` | Hook records command, cwd, exit status only |
| 11 | M11 Benchmarks and polish | `M11: fixture corpus, benchmarks, docs, packaging` | Measured results published with methodology |

## Platform note

WTF targets Linux first. Python's `subprocess` also works on Windows, so most
milestones can be developed here. PTY mode and shell hooks (M10) remain
Linux-only and are tested in CI.
