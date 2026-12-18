# WTF
WTF is a local-first terminal diagnostic and remediation engine that explains failed commands, extracts key evidence from noisy output, and redacts sensitive data before inference. It diagnoses common errors via deterministic rules (with optional local LLM fallback), classifies fix risk, runs approved fixes under policy, and verifies resolution.

## Status

Early development, implemented in Python (3.10+). Milestones M0 (skeleton),
M1 (core types), M2 (subprocess runner), M3 (log reduction) and M4
(redaction) are done.

* [docs/roadmap.md](docs/roadmap.md): the stage-by-stage plan
* [docs/cli.md](docs/cli.md): commands and exit codes
* [docs/runner.md](docs/runner.md): how `wtf run` captures output
* [docs/parsing.md](docs/parsing.md): how logs are reduced to evidence
* [docs/privacy.md](docs/privacy.md): what redaction catches and what it can miss
* [docs/error-handling.md](docs/error-handling.md): core types and error policy

## Development setup

```sh
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # Linux/macOS
pip install -e ".[dev]"
```

Check everything before committing:

```sh
ruff check . && ruff format --check .
mypy
pytest
```
