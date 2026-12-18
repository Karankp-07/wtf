# WTF
WTF is a local-first terminal diagnostic and remediation engine that explains failed commands, extracts key evidence from noisy output, and redacts sensitive data before inference. It diagnoses common errors via deterministic rules (with optional local LLM fallback), classifies fix risk, runs approved fixes under policy, and verifies resolution.

## Status

Early development, implemented in Python (3.10+). Milestones M0 (skeleton), M1
(core types) and M2 (subprocess runner) are done. See [docs/roadmap.md](docs/roadmap.md) for the stage-by-stage plan and
[docs/cli.md](docs/cli.md) for commands and exit codes, and
[docs/error-handling.md](docs/error-handling.md) for the core types and error policy.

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
