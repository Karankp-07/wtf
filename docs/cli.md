# Command line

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
Settings are described in [configuration.md](configuration.md).

## wtf run

`wtf run -- COMMAND [ARG...]` runs a command, shows its output as usual,
captures it, and returns the command's own exit status.

### Options

| Option | Default | Meaning |
|--------|---------|---------|
| `--fix` | off | After a failure, offer to try a fix; see [remediation.md](remediation.md) |
| `--yes` | off | With `--fix`, do not ask before read-only commands |
| `--llm`, `--no-llm` | from settings | Ask the [local model](configuration.md#local-model) when no rule matches |
| `--json` | off | Print the report as JSON; see [Output](#output) |
| `--timeout SECONDS` | none | Stop the command after this long (exit 124) |
| `--max-output-bytes N` | 2097152 (2 MiB) | Bytes kept per stream; minimum 1024 |
| `--pty` | off | Run the command in a terminal of its own; see [below](#terminal-mode) |
| `--no-echo` | off | Capture without printing the command's output |

`--timeout` and `--max-output-bytes` can also be set in the
[configuration](configuration.md). Options go before `--`. Everything after `--` belongs to the command.

### Behaviour

* **No shell.** The argument list is executed directly. `;`, `|`, `$VAR`, `*`
  and quotes are passed to the program as plain text. To use shell features,
  run a shell explicitly: `wtf run -- bash -c '...'`.
* **Separate streams.** stdout and stderr are captured separately and read
  at the same time by two threads, so heavy output on both cannot deadlock.
* **Bounded memory.** Each stream keeps its first 25% and last 75% of the
  limit. The dropped middle is replaced by `[wtf: N bytes omitted]`, the
  record is marked truncated, and the total byte count is kept. The echoed
  output on your terminal is never cut.
* **Honest status.** After the command ends, WTF prints one `[runner]` line on
  stderr saying how it ended, and one more per truncated stream.

### Terminal mode

Some programs only ask questions, draw a screen or use colours when they talk
to a terminal. `wtf run --pty -- COMMAND` gives the command a pseudo-terminal:

* Keys are passed on as typed, so Ctrl-C and Ctrl-D reach the command from its
  own terminal.
* Text piped into WTF is passed on without being echoed, in lines of up to 4095
  bytes; a Ctrl-D byte ends it. After the end, Ctrl-D is repeated for as long as
  the command runs. Most password prompts discard waiting input, so they
  cannot be answered through a pipe.
* A fix tried with `--fix` runs without a terminal; only the original command
  gets one.
* The command's terminal has the size of yours and follows it when it changes.
* stdout and stderr arrive as one stream. It is recorded as stdout and shown
  on WTF's stdout.
* Everything shown can be part of the report, including typed text the program
  echoes. Passwords are normally not echoed.

Full-screen programs work, but redrawn screens make poor evidence. Not every
terminal program is tested. Linux only; Windows has no `--pty`.

### Signals

* **Ctrl-C** reaches the command directly from the terminal. WTF keeps waiting
  so it can report the real result. Press Ctrl-C a second time to send the
  command SIGTERM, and a third time to kill it.
* **Ctrl-C with `--pty`** is only a key passed to the command, however often it
  is pressed. To stop a command that ignores it, send SIGTERM to WTF.
* **SIGTERM and SIGHUP** sent to WTF are passed on to the command.
* **Timeout** sends SIGTERM, waits 3 seconds, then kills the command.

### Limitations

* On timeout, only the command itself is stopped. Processes it started in the
  background may keep running.
* If a background process keeps the output pipe open after the command
  exits, WTF waits 2 seconds, then reports that the output may be incomplete.
* When nobody reads WTF's output any more, as in `wtf run -- yes | head -1`, the
  command's own output is closed too, so it ends as it would without WTF.
* On Windows, `.cmd` and `.bat` commands such as `npm` are not found by name,
  and signal handling is limited. WTF targets Linux first.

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
| 64 | Usage error: unknown option, missing argument, no subcommand, or a log file that does not exist |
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

## Bash hook

`wtf run` is the only way to capture a command's output. The bash hook covers
the case where a command failed and you did not use it: it remembers what was
run, so you can look it up and run it again under WTF.

### Setup

Add this line to `~/.bashrc`:

```sh
eval "$(wtf hook bash)"
```

Then, after a failure:

```console
$ wtf hook last
Command:  make build
Status:   2
Folder:   /home/alex/project
Started:  2026-12-21 10:15:02, took about 4s
Its output was not recorded. To diagnose it, run it again with `wtf run -- COMMAND`.
```

### What it does

* It runs before each prompt and records the last command if it failed. The
  recording happens in the background, so the prompt does not wait.
* It stores the command line, exit status, folder, start time and duration of
  the latest failure only. Likely secrets are redacted first, as described in
  [security.md](security.md#redaction). The file is `last_command.json`, next to
  the [saved report](configuration.md#saved-report).
* It never sees or stores output.
* `$?` is unchanged for the rest of your prompt setup.

Set `save_last = false` in the [configuration](configuration.md) to record
nothing.

### Limitations

* bash only.
* `PIPESTATUS` is overwritten, so a prompt that shows the status of every
  command in a pipeline only sees the last one.
* It relies on bash history. A command that history leaves out, such as one
  starting with a space under `HISTCONTROL=ignorespace`, is not recorded, and
  repeating the same command under `ignoredups` is not recorded again.
* Commands stopped with Ctrl-C (status 130) are skipped.
