# CLI contract

## Commands

```
wtf run [OPTIONS] -- COMMAND [ARG...]
                              Run a command and capture its output (diagnosis in M6)
wtf diagnose --input FILE     Diagnose a saved log (M6)
wtf explain --last            Explain the last diagnosis (M6)
wtf rules list                List the built-in diagnostic rules
wtf config show               Show effective configuration (M6)
wtf doctor                    Check the environment, including Ollama (M7)
wtf --version                 Print version
wtf --help                    Print help
```

Place the command after `--` so its own options are not parsed by WTF.
See [runner.md](runner.md) for `run` options, signals and limitations.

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

`wtf run` returns the command's own exit status. When the command has none
of its own, it returns:

| Code | Meaning |
|------|---------|
| 124 | The command timed out |
| 126 | The command was found but could not be executed |
| 127 | The command was not found |
| 128 + N | The command was killed by signal N (Linux) |

Codes 64 to 70 above apply only when WTF fails before running a command.
