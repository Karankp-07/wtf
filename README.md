# WTF

WTF is a local-first terminal diagnostic and remediation engine. It runs a
failing command, extracts the evidence from noisy output, redacts likely
secrets before anything leaves the process, and diagnoses common failures
with deterministic rules, with an optional local model for unfamiliar ones.
Proposed fixes are risk-classified, run only with approval, and verified
against the original failure.

> **Status:** early development. Output capture, log reduction, redaction and
> rule-based diagnosis are built; wiring them into `wtf run`, the local model
> and remediation are next.
> See the [roadmap](docs/roadmap.md).

## Requirements

* Python 3.10 or newer
* Linux is the primary target. Windows works for `wtf run`; signal handling
  there is limited.
* No runtime dependencies beyond the Python standard library.

## Install

```sh
git clone https://github.com/Karankp-07/wtf.git
cd wtf
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
```

## Usage

```sh
wtf run -- make build
```

The command runs as usual, with its output shown live and captured. WTF
then reports how it ended and exits with the command's own status:

```
[runner] command exited with status 2 after 3.41s
```

Options go before `--`:

```sh
wtf run --timeout 60 --max-output-bytes 1048576 -- pytest -x
```

`wtf rules list` shows the built-in diagnostic rules. `wtf --help` lists every
command. Commands that are not built yet say so and
exit with code 69; see [docs/cli.md](docs/cli.md).

## Documentation

| Document | Contents |
|----------|----------|
| [architecture.md](docs/architecture.md) | Pipeline, packages, data contracts, error policy |
| [cli.md](docs/cli.md) | Commands and exit codes |
| [runner.md](docs/runner.md) | How `wtf run` captures output, signals, limits |
| [parsing.md](docs/parsing.md) | How output is reduced to evidence |
| [privacy.md](docs/privacy.md) | What redaction catches and what it can miss |
| [rules.md](docs/rules.md) | Diagnostic rules: catalogue, matching, format |
| [roadmap.md](docs/roadmap.md) | Milestones and their acceptance criteria |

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
with a stated reason; the likely next ones are a TOML reader for Python 3.10
(configuration) and an HTTP client for the local model, if the standard
library proves insufficient.

Two helper scripts show the pipeline stages on any file:

```sh
python scripts/reduce_log.py build.log     # evidence extraction
python scripts/redact_file.py build.log    # redaction report
```

Test fixtures are synthetic. The redaction corpus stores templates, and fake
secrets are generated at test time, so the repository contains no
secret-shaped strings.

## License

MIT. See [LICENSE](LICENSE).
