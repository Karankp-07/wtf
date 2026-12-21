# CLI contract

## Commands

```
wtf run [OPTIONS] -- COMMAND [ARG...]
                              Run a command and diagnose it if it fails
wtf diagnose --input FILE     Diagnose a saved log
wtf explain --last            Show the last diagnosis in full
wtf rules list                List the built-in diagnostic rules
wtf hook bash                 Print the bash hook that remembers failed commands
wtf hook last                 Show the last failed command the hook recorded
wtf config show               Show the settings in effect
wtf doctor                    Check the configuration, the rules and the local model
wtf --version                 Print version
wtf --help                    Print help
```

Place the command after `--` so its own options are not parsed by WTF.
See [runner.md](runner.md) for `run` options, signals and limitations, and
[configuration.md](configuration.md) for settings.

`wtf run --fix` can try a fix and verify it; see [remediation.md](remediation.md).

## Output

Text in reports and messages is stripped of terminal control codes and likely
secrets. If something goes wrong while WTF prepares a report, it says so and
still exits with the command's status.

`wtf run` leaves stdout to the command and writes its own messages to stderr.
The other subcommands print their result on stdout.

`--json` (for `run`, `diagnose` and `explain`) prints the report as one JSON
object on stdout. With `wtf run --json`, the command's own output goes to
stderr so that stdout stays parseable. Fields:

| Field | Content |
|-------|---------|
| `report_version` | Format version, currently 1 |
| `source` | The redacted command, or the name of the log file |
| `exit_status` | How the command ended the first time; null for a log file. After a `--fix` rerun, `wtf run` itself exits with the rerun's status |
| `diagnoses` | Best first; empty when nothing matched or the command succeeded |
| `context` | The reduced output, its evidence lines, and size and truncation facts |
| `model_note` | What was sent to a local model, or why it gave no answer; empty when none was asked |
| `fix` | The fix tried with `--fix`: command, risk, approval, exit status, verification; null otherwise |
| `redactions` | Kind, position and length of each redaction, never the value |

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 64 | Usage error: unknown option, missing argument, or no subcommand |
| 65 | Malformed input data (configuration, rules, saved report) |
| 66 | Nothing to show: no diagnosis or failed command has been saved yet |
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
