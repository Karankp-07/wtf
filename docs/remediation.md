# Fixing and verifying

```sh
wtf run --fix -- COMMAND
```

When the command fails, WTF shows the diagnosis and then offers to try a fix:
the matching rule's command, if it has one, or a command you type. It is
classified, previewed, and run only after you agree. Then the original command
is run again to see whether the failure is gone.

So far only the port rule has a command, the read-only `ss -ltnp`, so in
practice you type the fix yourself.

A command suggested by a [local model](configuration.md#local-model) is shown
in the report with its risk but never offered. You can type it yourself if you
judge it to be right.

## Risk and policy

| Risk | Examples | Policy |
|------|----------|--------|
| Read only | `ls`, `ss -ltnp`, `pip show NAME` | Asks; `--yes` skips the question |
| Modifies files | `git fetch`, `mkdir -p DIR`, `pip install NAME` | Always asks |
| High risk | `rm`, `sudo`, `chmod`, `kill`, `git reset`, `git push --force` | Refused |
| Unknown | everything else | Refused |

**This is a policy gate, not a sandbox.** It judges how a command is written,
not what the program does: installing a package runs that package's code, for
example. It is deliberately strict, so many harmless commands are refused as
unknown; run those yourself. Unknown includes:

* any shell syntax, even quoted: `;`, `&&`, `|`, `>`, `$`, backticks, `*`;
* shells and interpreters, such as `sh -c` and `python -c`;
* programs given by path, and environment assignments before a command;
* options and arguments not on the list for that command;
* `git status`, `git log` and `git diff`, because a repository's own settings
  can make them start other programs, and `python -m pip`, because it runs a
  `pip.py` from the current folder if there is one.

## What happens on approval

* The preview shows the command, the program file it resolves to, the
  directory, the risk, and what will be rerun.
* Just before running, the program is looked up again. If the name now leads to
  a different file, nothing runs. A program that comes from the current folder,
  directly or through a link, is refused.
* The command runs without a shell, with the same time and output limits as
  the original.

## Verification

| Result | Meaning |
|--------|---------|
| passed | The original command now succeeds |
| failed | The original command still fails |
| inconclusive | The rerun timed out, was interrupted, or could not start |
| not run | The fix was declined, refused, failed itself, or only read data |

A fix that exits with status 0 is not proof of anything; only the rerun
decides. When there is a rerun, `wtf run` exits with its status.

Rerunning means the original command runs twice. Do not use `--fix` with a
command that must not be repeated.

The saved report records the fix, its risk, whether it was approved, its exit
status and the result, in redacted form.
