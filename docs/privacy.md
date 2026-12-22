# Privacy and redaction

WTF redacts likely secrets before inference and before anything is stored.
Redaction reduces exposure; it does not guarantee that every secret is found.
The code is in `src/wtf/privacy/`.

To see what is redacted in a log, run `wtf diagnose --input FILE --json`: the
`redactions` field lists each finding, never the value.

## What is detected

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

## What is deliberately left alone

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

## Findings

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

## Order in the pipeline

WTF removes terminal codes, then redacts, then reduces. A colour code inside a
secret would otherwise hide it from the detectors and disappear later.
Reducing last matters too: reduction shortens very long lines and could cut a
secret in half, leaving a fragment no detector recognises. Redacting first also
means evidence lines are already safe.

## Tests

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

## Known limitations

* Short options that take a password are only recognised for the programs in
  the table above.
* A value on the line after its name is only recognised when it is quoted, or
  stands alone there and has a digit. After a flag, it is not recognised.
* Redaction applies to WTF's report and everything derived from it. The
  command's own live output is shown on your terminal unchanged.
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
