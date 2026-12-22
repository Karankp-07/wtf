# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a
minor version may change commands, settings or the JSON report.

## 0.1.1 (2026-12-22)

* On Windows, `wtf run` starts the program that `PATH` names. It could start the
  Python that WTF itself runs on instead of a virtual environment's.

## 0.1.0 (2026-12-22)

First release.

* `wtf run`: runs a command without a shell, keeps its output and exit status,
  and diagnoses it when it fails.
* `wtf run --pty`: gives the command a terminal of its own, for interactive
  programs. Not on Windows.
* `wtf diagnose` and `wtf explain`: diagnose a saved log, show the last report.
* Reduction of compiler, linker, Python and Git output to its evidence, with a
  general fallback for everything else.
* Redaction of likely secrets before anything is reported, saved or sent.
* 11 built-in diagnostic rules.
* `wtf run --fix`: runs an approved, risk-classified fix, then verifies it by
  rerunning the original command.
* Optional diagnosis by a local Ollama model when no rule matches.
* A bash hook that remembers the last failed command.
* A benchmark with labelled failures and secrets.
