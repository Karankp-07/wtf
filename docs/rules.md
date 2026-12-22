# Diagnostic rules

Rules diagnose well-understood failures without a model: they are fast,
offline, explainable and tested. The code is in `src/wtf/diagnosis/`, and the
built-in catalogue is `src/wtf/diagnosis/builtin_rules.json`.

```sh
wtf rules list
```

## Catalogue

| Rule | Recognises | Reports |
|------|------------|---------|
| `process.address_in_use` | `address already in use`, `EADDRINUSE`, `port is already allocated`, `Port 8080 was already in use`, and the Windows wording | the port |
| `shell.command_not_found` | sh, bash, zsh, fish, cmd and PowerShell "not found" messages | the command |
| `filesystem.permission_denied` | `Permission denied`, `EACCES`, `Operation not permitted`, `Access to the path ... is denied` (not SSH keys, the Docker socket or privileged ports) | the path |
| `git.non_fast_forward` | rejected pushes (`non-fast-forward`, `fetch first`) | the branch |
| `python.module_missing` | `ModuleNotFoundError`, `ImportError: No module named`, `python -m` with a missing module | the module |
| `compiler.missing_header` | `fatal error: x.h: No such file or directory`, `'x.h' file not found`, MSVC `C1083` | the header |
| `linker.undefined_reference` | `undefined reference to`, `ld: undefined symbol`, macOS `Undefined symbols`, MSVC `LNK2019` | the symbol |
| `linker.missing_library` | `cannot find -lfoo`, macOS `library 'foo' not found`, MSVC `LNK1181` | the library |
| `docker.build_step_failed` | failed `RUN` steps (BuildKit and classic builder) | the step |
| `npm.package_resolution` | `ERESOLVE`, unresolvable peer dependencies, `ETARGET` | the package |
| `pip.no_matching_distribution` | `No matching distribution found`, `Could not find a version` (not when pip could not reach the index) | the requirement |

Each diagnosis gives a root cause, a next step and how to verify the fix.
A rule can also name a command that helps, which `wtf run --fix` can offer
(see [remediation.md](remediation.md)). It is fixed text: nothing taken from
the output is ever placed into a command. Where a common "fix" is
harmful, the next step says so (for example `git push --force`, `chmod 777`,
`npm --force`).

## How matching works

Rules run on the reduced, redacted output (see [parsing.md](parsing.md) and
[privacy.md](privacy.md)), so they only ever see text that is safe to show.

* `all`: every pattern must match some line.
* `any`: at least one pattern must match (when the list is not empty).
* `none`: no pattern may match; used to exclude look-alikes, such as SSH key
  failures for the permission rule.

Patterns are case-insensitive regular expressions. The evidence of a
diagnosis is the exact lines its patterns matched (at most 5, strongest first).

**Ranking.** When several rules match, the best comes first:

1. The rule whose matched lines rank highest in the parser's evidence. The
   parser puts the likely root cause first, so in a Docker build that failed
   because pip found no release, the pip rule beats the Docker rule.
2. Then the rule with more patterns matched.
3. Then file order.

When nothing matches, WTF can ask a local model; see
[local-model.md](local-model.md).

**Extraction.** A rule can pull values such as a port or module name into its
messages. Each value has patterns with a named group and a default used when
nothing is found. Only the lines the rule matched are searched, so a loose
pattern cannot pick up a value from an unrelated line. Set `"anywhere": true`
when the detail sits on another line, as with npm's peer dependencies. Values
are capped at 120 characters.

## Rule format (version 1)

```json
{
  "format_version": 1,
  "rules": [
    {
      "id": "python.module_missing",
      "category": "python",
      "title": "Python module not installed",
      "match": {"any": ["ModuleNotFoundError: No module named"]},
      "extract": {
        "module": {
          "patterns": ["No module named '(?P<module>[^']+)'"],
          "default": "a module"
        }
      },
      "root_cause": "Python could not import {module}.",
      "next_step": "Check that the project's dependencies are installed.",
      "verification": "Rerun the original command.",
      "command": ["git", "status"],
      "limitations": ["Optional: known blind spots of this rule."]
    }
  ]
}
```

The file is validated when it is loaded, and any problem stops WTF with exit
code 65 and the path of the bad field, for example
`builtin_rules.json.rules[3].extract.module.patterns[0]`. Checks:

* unknown fields, missing fields and wrong types;
* the format version is one this build reads;
* ids are unique and look like `family.name`;
* every pattern compiles and does not match every line;
* a rule has at least one `all` or `any` pattern;
* every extract pattern defines its named group, and every default is set;
* templates only use `{name}` placeholders the rule extracts, with no
  formatting options, and every extracted value is used.

## Adding a rule

1. Add it to `builtin_rules.json`. Prefer a few specific patterns over broad
   ones: a large catalogue of loose rules is worse than a small, precise one.
2. Add matching and non-matching lines to `tests/diagnosis/test_engine.py`.
3. If a realistic log exists, add it to `tests/fixtures/logs/` with its
   expected rule in `manifest.json`.
4. Run `python -m benchmarks.run --misses` and check that no other case changed;
   see [benchmarks.md](benchmarks.md).

## Limitations

* Rules see one log at a time and have no knowledge of the project, so a
  diagnosis names the likely cause, not a certain one.
* Matching is by text. A tool that changes its wording can stop a rule from
  matching until the rule is updated.
* Only the built-in catalogue is loaded; there are no user-defined rule files.
