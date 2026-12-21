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

See [local-model.md](local-model.md) for what the model receives.

Command line options override the file. An unknown setting or a bad value
stops WTF before it runs anything, with exit code 65 and the name of the
setting.

## Saved report

After a diagnosis, WTF saves the redacted report (never the raw output) to
`$XDG_STATE_HOME/wtf/last_report.json`, or `~/.local/state/wtf/`. Only the
latest one is kept, readable by its owner only. The optional
[bash hook](shell-integration.md) saves the last failed command line the same
way. Set `save_last = false` to store nothing.
