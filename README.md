# WTF

WTF is a local-first terminal diagnostic and remediation engine. It runs a
failing command, extracts the evidence from noisy output, redacts likely
secrets before anything leaves the process, and diagnoses common failures
with deterministic rules, with an optional local model for unfamiliar ones.
Proposed fixes are risk-classified, run only with approval, and verified
against the original failure.

> **Status:** 0.1.0, alpha. The full loop works: capture, redact, reduce,
> diagnose, try an approved fix, verify. See the [roadmap](docs/roadmap.md)
> and [measured accuracy](docs/benchmarks.md).

## Requirements

* Python 3.10 or newer
* Linux is the primary target. Windows works for `wtf run`; signal handling
  there is limited.
* No runtime dependencies on Python 3.11 or newer; Python 3.10 needs `tomli`.

## Install

```sh
git clone https://github.com/Karankp-07/wtf.git
cd wtf
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install .
```

On Debian and Ubuntu, `python3 -m venv` needs the `python3-venv` package. To
have `wtf` available everywhere, run `pipx install .` in the cloned folder
instead. A local model is optional; see [local-model.md](docs/local-model.md).

## Usage

```console
$ wtf run -- python app.py
Traceback (most recent call last):
  File "app.py", line 1, in <module>
    import requests
ModuleNotFoundError: No module named 'requests'
[runner] command exited with status 1 after 0.05s
[privacy] no likely secrets found
[parser] python: 142 bytes reduced to 141
[diagnosis] rule: python.module_missing
Cause: Python could not import requests: it is not installed for the interpreter that ran the program.
Evidence:
  - ModuleNotFoundError: No module named 'requests'
Suggested next step:
  Check which interpreter ran the program and whether the project's dependencies are installed for it, for example in the active virtual environment.
Verification: Rerun the original command with the same interpreter.
Limitation: The module may also be missing because of a typo or a local file shadowing the package name.
No command was executed automatically.
```

The command's output is shown live, and `wtf run` exits with the command's own
status, so it can replace the command in scripts.

With `--fix`, WTF offers to try a fix after a failure. Risky and unfamiliar
commands are refused, and success is judged by rerunning the original command:

```console
$ wtf run --fix -- ./report.sh
...
[fix] Type a command to try, or Enter to skip: mkdir out
[fix] command:   mkdir out
[fix] program:   /usr/bin/mkdir
[fix] directory: /home/alex/project
[fix] risk:      modifies_files: it changes files or installs packages
[fix] then:      rerun ./report.sh
[fix] Run this? [y/N] y
...
[fix] mkdir out: exit status 0
[verify] passed: the original command now succeeds
```

Other subcommands:

```sh
wtf diagnose --input build.log   # diagnose a saved log
wtf explain --last               # show the last diagnosis in full
wtf rules list                   # list the built-in rules
wtf hook last                    # the last failed command (needs the bash hook)
wtf config show                  # show the settings in effect
wtf doctor                       # check the setup
```

Add `--json` to `run`, `diagnose` or `explain` for machine-readable output.

## Documentation

| Document | Contents |
|----------|----------|
| [architecture.md](docs/architecture.md) | Pipeline, packages, data contracts, error policy |
| [cli.md](docs/cli.md) | Commands and exit codes |
| [configuration.md](docs/configuration.md) | Settings and where files are kept |
| [runner.md](docs/runner.md) | How `wtf run` captures output, signals, limits |
| [parsing.md](docs/parsing.md) | How output is reduced to evidence |
| [privacy.md](docs/privacy.md) | What redaction catches and what it can miss |
| [rules.md](docs/rules.md) | Diagnostic rules: catalogue, matching, format |
| [remediation.md](docs/remediation.md) | Fixes: risk levels, approval, verification |
| [shell-integration.md](docs/shell-integration.md) | The bash hook that remembers failed commands |
| [local-model.md](docs/local-model.md) | The optional Ollama model: setup, what it receives, how answers are checked |
| [threat-model.md](docs/threat-model.md) | What WTF protects against, and what it does not |
| [benchmarks.md](docs/benchmarks.md) | Measured accuracy, latency and memory, and how to repeat them |
| [roadmap.md](docs/roadmap.md) | Milestones and their acceptance criteria |

## Accuracy

On labelled cases whose author never saw the rules' patterns, before any tuning
on them, the right rule came first for 33 of 42 failures it should know, it was
never wrong when it gave a diagnosis (33 of 33), and 28 of 35 secrets were
redacted. The cases are synthetic and few. [benchmarks.md](docs/benchmarks.md)
has the method, all results and what changed since.

## Development

```sh
pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy
pytest --cov
```

CI runs the same checks on every push and pull request, and fails if branch
coverage drops below 90%.

Development tools: pytest and pytest-cov (tests and coverage), ruff (lint
and format), mypy (strict type checking). Runtime dependencies are added only
with a stated reason.

Test fixtures are synthetic. The redaction corpus stores templates, and fake
secrets are generated at test time, so the repository contains no
secret-shaped strings.

## License

MIT. See [LICENSE](LICENSE).
