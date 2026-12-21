# CLI contract

## Commands

```
wtf run [OPTIONS] -- COMMAND [ARG...]
                              Run a command and diagnose it if it fails
wtf diagnose --input FILE     Diagnose a saved log
wtf explain --last            Show the last diagnosis in full
wtf rules list                List the built-in diagnostic rules
wtf config show               Show the settings in effect
wtf doctor                    Check the environment, including Ollama (M7)
wtf --version                 Print version
wtf --help                    Print help
```

Place the command after `--` so its own options are not parsed by WTF.
See [runner.md](runner.md) for `run` options, signals and limitations, and
[configuration.md](configuration.md) for settings.

Subcommands that are not built yet print a message naming their milestone and
exit with code 69. They never report success.

## Output

`wtf run` leaves stdout to the command and writes its own messages to stderr.
The other subcommands print their result on stdout.

`--json` (for `run`, `diagnose` and `explain`) prints the report as one JSON
object on stdout. With `wtf run --json`, the command's own output goes to
stderr so that stdout stays parseable. Fields:

| Field | Content |
|-------|---------|
| `report_version` | Format version, currently 1 |
| `source` | The redacted command, or the name of the log file |
| `exit_status` | Status `wtf run` exits with; null for a log file |
| `diagnoses` | Best first; empty when nothing matched or the command succeeded |
| `context` | The reduced output, its evidence lines, and size and truncation facts |
| `redactions` | Kind, position and length of each redaction, never the value |

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 64 | Usage error: unknown option, missing argument, or no subcommand |
| 65 | Malformed input data (configuration, rules, saved report) |
| 66 | Nothing to show: no diagnosis has been saved yet |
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
