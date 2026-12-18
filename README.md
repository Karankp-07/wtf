# WTF
WTF is a local-first terminal diagnostic and remediation engine that explains failed commands, extracts key evidence from noisy output, and redacts sensitive data before inference. It diagnoses common errors via deterministic rules (with optional local LLM fallback), classifies fix risk, runs approved fixes under policy, and verifies resolution.

## Status

Early development, implemented in Python (3.10+). Milestone M0 (skeleton) is
done. See [docs/roadmap.md](docs/roadmap.md) for the stage-by-stage plan and
[docs/cli.md](docs/cli.md) for commands and exit codes.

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
