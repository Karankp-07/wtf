# Configuration

WTF reads `$XDG_CONFIG_HOME/wtf/config.toml`, or `~/.config/wtf/config.toml`
when that variable is not set. The file is optional. `wtf config show` prints
the settings in effect, in the same format.

```toml
[capture]
timeout = 600.0              # seconds; no limit when not set
max_output_bytes = 2097152   # kept per output stream, at least 1024

[privacy]
entropy = true               # redact long random-looking strings
mask_paths = false           # mask home and project folders and the username

[history]
save_last = true             # keep the last report and the last failed command

[llm]
enabled = false              # ask a local model when no rule matches
model = ""                   # required when enabled
url = "http://127.0.0.1:11434"   # must be on this machine
timeout = 60.0               # seconds to wait for an answer, at most 3600
```

See [local model](#local-model) for what the model receives.

Command line options override the file. An unknown setting or a bad value
stops WTF before it runs anything, with exit code 65 and the name of the
setting.

## Saved report

After a diagnosis, WTF saves the redacted report (never the raw output) to
`$XDG_STATE_HOME/wtf/last_report.json`, or `~/.local/state/wtf/`. Only the
latest one is kept, readable by its owner only. The optional
[bash hook](cli.md#bash-hook) saves the last failed command line the same
way. Set `save_last = false` to store nothing.

## Local model

When no rule matches, WTF can ask a model served by
[Ollama](https://ollama.com) on the same machine. This is off by default, and
everything else works without it.

### Setup

```sh
ollama pull MODEL
```

```toml
# ~/.config/wtf/config.toml
[llm]
enabled = true
model = "MODEL"
```

`wtf doctor` checks that the server answers and has the model. `--llm` and
`--no-llm` turn it on or off for one `wtf run` or `wtf diagnose`.

### What is sent

Only the reduced, redacted output (at most 12 KiB), and only when no rule
matched and the output contains something that looks like an error. The report
says so in an `[llm]` line. The address must be on this machine: other hosts
are refused, and proxies and redirects are not followed.

The model runtime processes this text on your machine and may keep its own
logs, depending on how it is configured.

### What is done with the answer

The answer is untrusted text:

* It must be one JSON object with exactly the expected fields and types.
  Anything else is rejected, including unknown fields and oversized answers.
* The evidence it quotes must appear in the output. Quotes that do not are
  dropped, and an answer with none left is rejected.
* Text is stripped of control characters and shortened before it is shown.
* A suggested command is displayed and never run.
* The diagnosis is labelled as unverified. The confidence shown is the model's
  own estimate, not a measured probability.

These checks catch answers that are malformed or invented outright. They do
not make a plausible answer correct.

If the server is missing, slow or gives no usable answer, the report says why
and `wtf run` still exits with the command's own status.
