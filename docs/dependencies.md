# Dependencies

WTF has no runtime dependencies yet; it uses only the Python standard library
(Python 3.10 or newer). Add a dependency only with a written reason here.

Development tools (`pip install -e ".[dev]"`):

| Tool | Why |
|------|-----|
| pytest | Unit and integration tests |
| ruff | Linting and formatting |
| mypy | Static type checking (strict mode) |

Possibly needed later: `tomli` for TOML config on Python 3.10 (M6), and an
HTTP client for the Ollama API (M7) if `urllib` proves insufficient.
