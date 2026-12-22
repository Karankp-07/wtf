# Shell integration

`wtf run` is the only way to capture a command's output. The bash hook covers
the case where a command failed and you did not use it: it remembers what was
run, so you can look it up and run it again under WTF.

## Setup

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

## What it does

* It runs before each prompt and records the last command if it failed. The
  recording happens in the background, so the prompt does not wait.
* It stores the command line, exit status, folder, start time and duration of
  the latest failure only. Likely secrets are redacted first, as described in
  [privacy.md](privacy.md). The file is `last_command.json`, next to the
  [saved report](configuration.md#saved-report).
* It never sees or stores output.
* `$?` is unchanged for the rest of your prompt setup.

Set `save_last = false` in the [configuration](configuration.md) to record
nothing.

## Limitations

* bash only.
* `PIPESTATUS` is overwritten, so a prompt that shows the status of every
  command in a pipeline only sees the last one.
* It relies on bash history. A command that history leaves out, such as one
  starting with a space under `HISTCONTROL=ignorespace`, is not recorded, and
  repeating the same command under `ignoredups` is not recorded again.
* Commands stopped with Ctrl-C (status 130) are skipped.
