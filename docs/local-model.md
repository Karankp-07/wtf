# Local model

When no rule matches, WTF can ask a model served by
[Ollama](https://ollama.com) on the same machine. This is off by default, and
everything else works without it.

## Setup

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

## What is sent

Only the reduced, redacted output (at most 12 KiB), and only when no rule
matched and the output contains something that looks like an error. The report
says so in an `[llm]` line. The address must be on this machine: other hosts
are refused, and proxies and redirects are not followed.

The model runtime processes this text on your machine and may keep its own
logs, depending on how it is configured.

## What is done with the answer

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
