# Roadmap

Milestones are built in dependency order. A milestone is done only when its
tests pass, its behaviour is documented, and it can be demonstrated.

| Milestone | Status | Done when |
|-----------|--------|-----------|
| M0 Project skeleton | done | `wtf --help`, `wtf --version`, lint, types and tests green |
| M1 Core types | done | `ExecutionRecord`, `DiagnosticContext`, `Diagnosis`, `Remediation` and enums defined, JSON round-trip tests |
| M2 Subprocess runner | done | Exit codes preserved, no deadlock on large stdout+stderr, truncation marked, timeout and Ctrl-C tests pass |
| M3 Log parsing and reduction | done | Evidence lines kept, repeated noise collapsed, fixture tests pass |
| M4 Redaction | done | Synthetic secret corpus passes, false-positive cases tested |
| M5 Rule engine | done | Rules validated at startup, deterministic match tests, `wtf rules list` works |
| M6 Diagnostic orchestration | done | `wtf run` and `wtf diagnose --input` produce a report and `--json` output (first MVP) |
| M7 Ollama fallback | done | Fake HTTP server tests, unavailable/timeout/bad JSON handled, `wtf doctor` reports status |
| M8 Risk analysis and approval | done | Unknown syntax denied, explicit approval flow, audit-safe record |
| M9 Remediation and verification | done | Passed / Failed / Inconclusive / NotRun reported honestly |
| M10 Shell metadata hooks | done | Hook records command, cwd, exit status only |
| M11 Benchmarks and polish | done | Measured results published with methodology |

## Platform support

Linux is the primary target. `wtf run` also works on Windows, and CI runs the
test suite on both. The bash hook is tested on Linux.

## Not planned yet

* A PTY mode, so that `wtf run` can capture interactive programs.
* Hooks for shells other than bash.
