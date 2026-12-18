# CLI contract

## Commands

```
wtf run -- COMMAND [ARG...]   Run a command, capture output, diagnose a failure (M2, M6)
wtf diagnose --input FILE     Diagnose a saved log (M6)
wtf explain --last            Explain the last diagnosis (M6)
wtf rules list                List loaded rules (M5)
wtf config show               Show effective configuration (M6)
wtf doctor                    Check the environment, including Ollama (M7)
wtf --version                 Print version
wtf --help                    Print help
```

Place the command after `--` so its own options are not parsed by WTF.

Subcommands that are not built yet print a message naming their milestone and
exit with code 69. They never report success.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 64 | Usage error: unknown option, missing argument, or no subcommand |
| 65 | Malformed input data (log, rule file, model output) |
| 69 | Subcommand not implemented in this build |
| 70 | Internal error |

From M2 on, `wtf run` returns the child process's exit status unchanged. The
codes above apply only when WTF fails before or instead of running a child.
