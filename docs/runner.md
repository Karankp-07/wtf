# Subprocess runner

`wtf run -- COMMAND [ARG...]` runs a command, shows its output as usual,
captures it, and returns the command's own exit status. The code lives in
`src/wtf/capture/runner.py`; it is the only module that starts processes.

## Options

| Option | Default | Meaning |
|--------|---------|---------|
| `--fix` | off | After a failure, offer to try a fix; see [remediation.md](remediation.md) |
| `--yes` | off | With `--fix`, do not ask before read-only commands |
| `--llm`, `--no-llm` | from settings | Ask the [local model](local-model.md) when no rule matches |
| `--json` | off | Print the report as JSON; see [cli.md](cli.md) |
| `--timeout SECONDS` | none | Stop the command after this long (exit 124) |
| `--max-output-bytes N` | 2097152 (2 MiB) | Bytes kept per stream; minimum 1024 |
| `--pty` | off | Run the command in a terminal of its own; see [below](#terminal-mode) |
| `--no-echo` | off | Capture without printing the command's output |

Options go before `--`. Everything after `--` belongs to the command.

## Behaviour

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

## Terminal mode

Some programs only ask questions, draw a screen or use colours when they talk
to a terminal. `wtf run --pty -- COMMAND` gives the command a pseudo-terminal:

* Keys are passed on as typed, so Ctrl-C and Ctrl-D reach the command from its
  own terminal. Input that is piped into WTF is passed on too, and the command
  may echo it, as a terminal does.
* The command's terminal has the size of yours and follows it when it changes.
* stdout and stderr arrive as one stream. It is recorded as stdout and shown
  on WTF's stdout.
* Everything shown can be part of the report, including typed text the program
  echoes. Passwords are normally not echoed.

Full-screen programs work, but redrawn screens make poor evidence. Not every
terminal program is tested. Linux only; Windows has no `--pty`.

## Exit status

`wtf run` exits with the command's own status. When the command has none
(timeout, not found, killed by a signal), see the codes in [cli.md](cli.md).

## Signals

* **Ctrl-C** reaches the command directly from the terminal, or as a typed key
  with `--pty`. WTF keeps
  waiting so it can report the real result. Press Ctrl-C a second time to
  send the command SIGTERM, and a third time to kill it.
* **SIGTERM and SIGHUP** sent to WTF are passed on to the command.
* **Timeout** sends SIGTERM, waits 3 seconds, then kills the command.

## Limitations

* On timeout, only the command itself is stopped. Processes it started in the
  background may keep running.
* If a background process keeps the output pipe open after the command
  exits, WTF waits 2 seconds, then reports that the output may be incomplete.
* Without `--pty`, programs see pipes rather than a terminal, so some turn off
  colours or progress bars.
* On Windows, `.cmd` and `.bat` commands such as `npm` are not found by name,
  and signal handling is limited. WTF targets Linux first.
