# Threat model

What WTF protects, what it does not, and where each protection is described.

WTF runs with your permissions, on your machine, on a command you chose to
run. Its input is not trustworthy: a program's output can contain anything,
including text written by someone else (a dependency's install script, a file
name in a cloned repository, a server's error message).

## What is protected

* **Secrets in output.** They should not reach the saved report, `--json`
  output or the local model.
* **Your files and system.** WTF should never do something destructive that
  you did not see and approve.
* **The result of your command.** Its exit status and output must stay what
  they would have been without WTF.

## Threats and answers

| Threat | Answer | What remains |
|--------|--------|--------------|
| Output contains secrets | Redacted before anything is reported, saved or sent ([privacy.md](privacy.md)) | Detection is pattern-based and misses some secrets; measured in [benchmarks.md](benchmarks.md) |
| Output tries to inject a command into a fix | Rule commands are fixed text; nothing from the output is placed in a command | None known |
| Output tries to mislead the diagnosis, for example by printing a fake error | Each diagnosis quotes the lines it is based on | A convincing fake gives a wrong diagnosis |
| Output persuades the local model to suggest something harmful (prompt injection) | The model's command is shown, never offered or run ([local-model.md](local-model.md)) | You could type it yourself; the risk classifier still applies to it |
| Terminal escape codes in output | Removed from everything WTF prints itself | The command's live output is passed through unchanged, as in any terminal |
| A typed fix uses shell syntax, chaining or substitution | No shell is involved, and any shell syntax is refused ([remediation.md](remediation.md)) | None known |
| A destructive or privileged fix (`rm`, `sudo`, `git push --force`) | Refused, also with `--yes` | None: run it yourself if you need it |
| A program in the current folder poses as a system tool | Programs from the current folder are refused, and the path is checked again just before running | A malicious program elsewhere on your `PATH` is trusted |
| An approved fix does more than it says | Its risk is shown first | WTF does not contain it: `pip install` runs the package's code |
| The model address points to another machine | Only loopback addresses are accepted; proxies and redirects are not followed | Whatever listens on that local port receives the redacted text |
| Huge or endless output | Capture, reduction and model answers all have size limits | A failure in the dropped middle of the output can be missed |
| Another user reads the saved report | Files are created readable by their owner only | On Windows, the folder's own permissions apply |

## Not goals

* **A sandbox.** WTF does not isolate the command it runs or the fixes you
  approve. The risk classifier is a gate, not containment.
* **Complete redaction.** Do not publish a report without reading it.
* **Protection from someone who already controls your account,** your `PATH`,
  WTF's configuration or its installed files.
* **Safety as root.** Do not run WTF as root for normal work.
