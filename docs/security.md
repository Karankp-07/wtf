# Security

What WTF protects, what it does not, and how secrets are redacted.

WTF runs with your permissions, on your machine, on a command you chose to
run. Its input is not trustworthy: a program's output can contain anything,
including text written by someone else (a dependency's install script, a file
name in a cloned repository, a server's error message).

## Reporting a vulnerability

Open an [issue](https://github.com/Karankp-07/wtf/issues) saying that you found
a security problem, without the details or any real secret. You will be asked
for them privately. Only the latest release gets fixes.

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
| Output contains secrets | Redacted before anything is reported, saved or sent ([below](#redaction)) | Detection is pattern-based and misses some secrets; measured in [benchmarks.md](benchmarks.md) |
| Output tries to inject a command into a fix | Rule commands are fixed text; nothing from the output is placed in a command | None known |
| Output tries to mislead the diagnosis, for example by printing a fake error | Each diagnosis quotes the lines it is based on | A convincing fake gives a wrong diagnosis |
| Output persuades the local model to suggest something harmful (prompt injection) | The model's command is shown, never offered or run ([configuration.md](configuration.md#local-model)) | You could type it yourself; the risk classifier still applies to it |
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

## Redaction

Redaction reduces exposure; it does not guarantee that every secret is found.
The code is in `src/wtf/privacy/`.

To see what is redacted in a log, run `wtf diagnose --input FILE --json`: the
`redactions` field lists each finding, never the value.

### What is detected

Detection runs in four layers. When two layers match the same text, the
earlier layer wins, so a GitHub token inside an `Authorization` header is
labelled `GITHUB_TOKEN`, not `BEARER_TOKEN`.

| Layer | Detects | Placeholder |
|-------|---------|-------------|
| 1. Known formats | GitHub, GitLab, Slack, Stripe secret, Google API, OpenAI, Anthropic, npm, PyPI and SendGrid tokens; age secret keys; AWS access key IDs; JWTs; Slack webhook URLs | `[REDACTED_GITHUB_TOKEN]` and so on |
| 1. Private keys | The body of any `-----BEGIN ... PRIVATE KEY-----` block. The BEGIN and END lines stay. A block with no END line is redacted to the end of the text | `[REDACTED_PRIVATE_KEY]` |
| 2. Headers | `Authorization: Bearer/Basic/token ...`, `Bearer <value>`, `X-Api-Key`, `Private-Token`, `Cookie`, `Set-Cookie` | `[REDACTED_BEARER_TOKEN]`, `[REDACTED_BASIC_AUTH]`, `[REDACTED_COOKIE]` |
| 2. URLs | The password in `scheme://user:password@host` | `[REDACTED_PASSWORD]` |
| 2. Assignments | `NAME=value`, `name: value`, `"name": "value"` where the name contains password, secret, token, api key, access key, private key, credential or session; also `?token=...` in URLs | by name: `PASSWORD`, `TOKEN`, `API_KEY`, `SECRET` and so on |
| 2. Flags | `--password value`, `--db-password value`, `--token=value`, also when the value is a separate argument | as above |
| 2. Notations | `mysql -pSECRET`, `curl -u user:SECRET`, `sshpass -p SECRET`, `-passin pass:SECRET`, `.netrc` lines, `aws configure` prompts, `define('DB_PASSWORD', '...')`, `htpasswd -b`, `;PWD=...` in connection strings, Terraform plans, `ConvertTo-SecureString`, "password for alex is ..." | as above |
| 3. Entropy | Strings of 24 or more characters that mix upper case, lower case and digits, have few vowels, and have at least 4.0 bits of entropy per character | `[REDACTED_HIGH_ENTROPY]` |
| 4. Paths (off by default) | The project folder, the home folder, other users' home folders, and the username | `~/[PROJECT]`, `~`, `[USER]` |

Only the secret value is replaced. Header names, variable names, URL hosts
and key block markers stay, so the output still makes sense.

### What is deliberately left alone

These look like secrets to a naive check but are kept, to avoid hiding
useful evidence:

* Hex hashes: commit IDs, `sha256:` digests, checksums, UUIDs.
* `sha512-...` integrity hashes, SSH public keys, and public key or
  certificate blocks.
* Placeholders: `${DB_PASSWORD}`, `os.environ["DB_PASSWORD"]`, `<your-api-key>`, `********`, `%s`, empty
  values, short numbers.
* Names that hold settings rather than secrets: `max_tokens`, `token_count`,
  `secret_rotation`, `PASSWORD_FILE`, `--password-file`.
* Prose: "Invalid token: unexpected character", "Bearer authentication is
  required". After a colon, a plain word only counts as a secret when the
  name looks like an identifier (`api_key:`) or the value has a digit.
* Usage text such as `[--token TOKEN]`.

### Findings

Every redaction produces a finding with the kind of secret, the layer that
found it, the line number and the length. Findings never contain the value,
so they are safe to print and store. A one-line summary looks like:

```
redacted 3 likely secrets (GITHUB_TOKEN x1, PASSWORD x2)
```

The command line is redacted as an argument list, so a secret that follows its
flag as a separate argument (`--password`, `value`) is caught even when it
contains spaces. A redacted command is for display only; rerunning one uses
the original arguments, which are kept in memory and never stored.

### Tests

`tests/fixtures/secrets/cases.json` holds two lists. Positive cases are
secrets in realistic surroundings: every secret must disappear, the expected
placeholder must appear, and the surrounding context must survive. Negative
cases are harmless lines that must come out unchanged. Any miss or false
alarm fails the test suite.

The detection rules were tuned while this corpus was built, so passing shows
that known cases keep working. For accuracy on cases the rules were not tuned
on, see [benchmarks.md](benchmarks.md).

The repository contains no secret-shaped strings. The corpus stores templates
such as `{{s}}` with a description (prefix, alphabet, length), and
`tests/privacy/synthetic.py` generates the fake values when the tests run.

### Known limitations

* Short options that take a password are only recognised for the programs in
  the table above.
* A value on the line after its name is only recognised when it is quoted, or
  stands alone there and has a digit. After a flag, it is not recognised.
* Redaction applies to WTF's report and everything derived from it. The
  command's own live output is shown on your terminal unchanged.
* An unquoted value ends at `;` or `&`, which separate fields in connection
  strings and URLs, so the rest of a password containing one is kept.
* When output is truncated, a secret at the cut can lose the part that makes
  it recognisable.
* A secret split across lines, or encoded (base64 of a token, URL-encoded),
  is not recognised.
* Secrets with no known format, no telling name and low randomness (for
  example a short dictionary-word password printed on its own) are missed.
* After a colon, `password: hunter` (a plain word with no digit) is not
  redacted, to keep prose readable. `password=hunter` is.
* Hex-only secrets are not caught by the entropy layer, because commit IDs
  and digests share their shape.
* The entropy layer can still hide a harmless random-looking identifier.
* Path masking needs the home folder, project folder and username; it does not
  find other personal data such as email addresses or hostnames.
* Local inference still processes the redacted text on your machine, and the
  model runtime may keep its own logs according to its configuration.
