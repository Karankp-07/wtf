# WTF

[![CI](https://github.com/Karankp-07/wtf/actions/workflows/ci.yml/badge.svg)](https://github.com/Karankp-07/wtf/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

WTF explains why a terminal command failed. Put `wtf run --` in front of a
command: it runs as usual, and if it fails, WTF finds the lines that matter,
names the likely cause and suggests a next step. With `--fix`, it can also try
a fix you approve and check that the command now works.

Everything happens on your machine. There is no account, no telemetry and no
cloud service.

> **Status:** 0.1.0, alpha. Linux is the primary platform; Windows is supported
> with [some limits](#limitations). See the [changelog](CHANGELOG.md).

## Contents

- [Features](#features)
- [Example](#example)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [Accuracy](#accuracy)
- [Limitations](#limitations)
- [Development](#development)
- [Documentation](#documentation)
- [License](#license)

## Features

- **Diagnosis with evidence.** 11 built-in rules cover Python, pip, npm, Git,
  Docker, C and C++ builds, ports, permissions and missing commands. Every
  diagnosis quotes the lines it is based on.
- **Safe to put in front of a command.** Output is shown live, and WTF exits
  with the command's own status, so scripts keep working.
- **Redaction first.** Likely passwords, tokens and keys are removed before
  anything is reported, saved or sent to a model.
- **Fixes under your control.** Commands are classified by risk. Destructive
  and unknown ones are refused, the rest need your approval, and success is
  judged by rerunning the original command.
- **Optional local model.** When no rule matches, WTF can ask an
  [Ollama](https://ollama.com) model on the same machine. Off by default.
- **Scriptable.** `--json` gives a report with a versioned format.

## Example

```console
$ wtf run -- python app.py
connecting with DB_PASSWORD=correct-horse-battery
Traceback (most recent call last):
  File "/home/alex/project/app.py", line 3, in <module>
    import psycopg
ModuleNotFoundError: No module named 'psycopg'
[runner] command exited with status 1 after 0.06s
[privacy] redacted 1 likely secret (PASSWORD x1)
[parser] python: 207 bytes reduced to 204
[diagnosis] rule: python.module_missing
Cause: Python could not import psycopg: it is not installed for the interpreter that ran the program.
Evidence:
  - ModuleNotFoundError: No module named 'psycopg'
Suggested next step:
  Check which interpreter ran the program and whether the project's dependencies are installed for it, for example in the active virtual environment.
Verification: Rerun the original command with the same interpreter.
Limitation: The module may also be missing because of a typo or a local file shadowing the package name.
No command was executed automatically.
```

The first five lines are the program's own output, passed through unchanged.
The password is redacted in the report WTF builds from it.

## Installation

WTF needs Python 3.10 or newer. It has no runtime dependencies on Python 3.11
and newer; on 3.10 it installs `tomli`.

With [pipx](https://pipx.pypa.io), which makes `wtf` available everywhere:

```sh
pipx install git+https://github.com/Karankp-07/wtf.git@v0.1.0
```

Or from a clone, in a virtual environment:

```sh
git clone https://github.com/Karankp-07/wtf.git
cd wtf
python3 -m venv .venv            # Windows: python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install .
```

On Debian and Ubuntu, `python3 -m venv` needs the `python3-venv` package.
Check the result with `wtf doctor`.

## Usage

| Command | Purpose |
|---------|---------|
| `wtf run -- COMMAND` | Run a command and diagnose it if it fails |
| `wtf diagnose --input FILE` | Diagnose a saved log |
| `wtf explain --last` | Show the last diagnosis in full, with the reduced output |
| `wtf rules list` | List the built-in rules |
| `wtf hook last` | Show the last failed command (needs the [bash hook](docs/shell-integration.md)) |
| `wtf config show` | Show the settings in effect |
| `wtf doctor` | Check the setup |

Options for WTF go before `--`; everything after it belongs to the command. No
shell is involved, so for pipes or variables, run one yourself:

```sh
wtf run -- make -j4
wtf run --timeout 600 -- pytest -x
wtf run --pty -- npm init                       # for programs that ask questions
wtf run -- bash -c 'cat data.csv | ./import.sh'
```

All options and exit codes are in [cli.md](docs/cli.md) and
[runner.md](docs/runner.md).

### Trying a fix

With `--fix`, WTF offers to run a command after a failure, then reruns the
original:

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

The original command runs a second time, so do not use `--fix` with a command
that must not be repeated. See [remediation.md](docs/remediation.md) for the
risk levels.

### JSON output

`run`, `diagnose` and `explain` accept `--json`. With `wtf run --json`, the
report goes to stdout and the command's own output to stderr:

```sh
wtf run --json -- make 2>/dev/null | jq -r '.diagnoses[0].root_cause'
```

The fields are listed in [cli.md](docs/cli.md#output).

## Configuration

Every setting has a default, so the file is optional. To change one, create
`~/.config/wtf/config.toml`. For example, to use a local model:

```toml
[llm]
enabled = true
model = "MODEL"      # a model you have pulled with Ollama
```

[configuration.md](docs/configuration.md) lists all settings and where WTF
keeps its files; [local-model.md](docs/local-model.md) covers the model setup
and what is sent to it.

## Architecture

A failed command passes through these steps. The live output on your terminal is
left alone; everything after the redaction step only sees redacted text.

```mermaid
flowchart TD
    A[Capture<br/>run the command, keep bounded output] --> B[Redact<br/>replace likely secrets]
    B --> C[Reduce<br/>keep the evidence, drop the noise]
    C --> D{Does a rule<br/>match?}
    D -->|yes| F[Report<br/>terminal or JSON]
    D -->|no| E[Local model<br/>optional, answer is validated]
    E --> F
    F -->|"with --fix"| G[Classify risk<br/>refuse or ask for approval]
    G --> H[Run the fix]
    H --> I[Verify<br/>rerun the original command]
```

| Path | Contents |
|------|----------|
| `src/wtf/capture/` | Runs commands and captures output; the only package that starts processes |
| `src/wtf/privacy/` | Secret detection and redaction |
| `src/wtf/parsing/` | Reduces compiler, Python, Git and other output to its evidence |
| `src/wtf/diagnosis/` | Rule engine and the built-in rules |
| `src/wtf/llm/` | Ollama client and validation of its answers |
| `src/wtf/safety/`, `remediation.py` | Risk classification, approved fixes, verification |
| `src/wtf/core/` | Shared data types, errors, exit codes |
| `src/wtf/pipeline.py`, `cli.py`, `commands.py` | Connect the steps and the command line |
| `benchmarks/`, `tests/` | Labelled accuracy cases and the test suite |

[architecture.md](docs/architecture.md) describes the dependencies between
packages, the data types and the error policy. The security assumptions are in
[threat-model.md](docs/threat-model.md).

## Accuracy

Measured on labelled cases before any tuning on them. Their author never saw
the rules' patterns.

| Measure | Result |
|---------|--------|
| Known failures given the right diagnosis | 33 of 42 (79%) |
| Diagnoses that were right | 33 of 33 (100%) |
| Secrets redacted | 28 of 35 (80%) |

The cases are synthetic and few, so treat these as estimates.
[benchmarks.md](docs/benchmarks.md) has the method, all results and what
changed since.

## Limitations

- **Redaction is not complete.** Read a report before you share it.
- **The risk check is not a sandbox.** An approved `pip install` still runs the
  package's code.
- **Capture is bounded.** Each stream keeps 2 MiB by default, so an error in
  the middle of a very large log can be lost. Raise it with
  `--max-output-bytes`.
- **Windows** has no `--pty`, does not find `.cmd` programs such as `npm` by
  name, and has limited signal handling.
- **The shell hook** supports bash only.
- **The local model** is tested against a fake server, not yet with real models.

## Development

```sh
pip install -e ".[dev]"

ruff check .            # lint
ruff format --check .   # formatting
mypy                    # strict type checking
pytest --cov            # tests; fails below 90% branch coverage
```

CI runs the same checks on Linux (Python 3.10 and 3.12) and Windows (3.12) for
every pull request and every push to `main`.

When you change something:

- add a test for the new behaviour, and update the document that describes it;
- keep test data synthetic: fake secrets are generated when the tests run, so
  the repository contains no secret-shaped strings;
- add a runtime dependency only with a stated reason.

[rules.md](docs/rules.md) explains the rule format, and
`python -m benchmarks.run` measures the effect of a rule or redaction change.

## Documentation

| Document | Contents |
|----------|----------|
| [cli.md](docs/cli.md) | Commands, JSON fields, exit codes |
| [configuration.md](docs/configuration.md) | Settings and where files are kept |
| [runner.md](docs/runner.md) | `wtf run` options, signals, terminal mode, limits |
| [remediation.md](docs/remediation.md) | Fixes: risk levels, approval, verification |
| [shell-integration.md](docs/shell-integration.md) | The bash hook that remembers failed commands |
| [local-model.md](docs/local-model.md) | The optional Ollama model |
| [architecture.md](docs/architecture.md) | Pipeline, packages, data types, error policy |
| [parsing.md](docs/parsing.md) | How output is reduced to evidence |
| [rules.md](docs/rules.md) | Rule catalogue, matching, format |
| [privacy.md](docs/privacy.md) | What redaction catches and what it can miss |
| [threat-model.md](docs/threat-model.md) | What WTF protects against, and what it does not |
| [benchmarks.md](docs/benchmarks.md) | Accuracy, latency and memory, and how to repeat them |
| [roadmap.md](docs/roadmap.md) | Milestones and what is not planned |

## License

[MIT](LICENSE)
