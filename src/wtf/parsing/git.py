"""Parser for common Git failures.

Only lines that are clearly from Git are claimed, so logs from other tools
that also print `error: ...` (cargo, for example) are not mistaken for Git.
Other `error:` lines are left to the fallback parser.
"""

from __future__ import annotations

import re

from wtf.parsing.base import LineMatch, Priority

# The specific failure: these name what went wrong.
_ROOT = [
    (re.compile(r"^\s*! \[(?:remote )?rejected\]"), "git_push_rejected"),
    (re.compile(r"^CONFLICT \([^)]*\): "), "git_merge_conflict"),
    (
        re.compile(r"^\S+: Permission denied \((?:publickey|password|keyboard-interactive)"),
        "git_auth",
    ),
    (re.compile(r"^fatal: (?!Could not read from remote repository)"), "git_fatal"),
    (
        re.compile(
            r"^error: (?:Your local changes to the following files would be overwritten"
            r"|The following untracked working tree files would be overwritten"
            r"|pathspec '.*' did not match"
            r"|src refspec .* does not match any"
            r"|cannot lock ref"
            r"|you need to resolve your current index first)"
        ),
        "git_error",
    ),
]

# Consequences: they confirm a failure but do not explain it.
_CONSEQUENCE = re.compile(
    r"^error: failed to push some refs"
    r"|^fatal: Could not read from remote repository"
    r"|^Automatic merge failed; fix conflicts"
    r"|^Merge conflict in "
)

_REMOTE_ERROR = re.compile(
    r"^remote: (?:(?:error|fatal):|Permission to \S+ denied\b)", re.IGNORECASE
)

_CONTEXT_BEFORE = re.compile(r"^To \S+|^From \S+|^Auto-merging ")
_CONTEXT_AFTER = re.compile(
    r"^hint: "
    r"|^\t"  # file lists under "would be overwritten"
    r"|^Please (?:commit your changes|move or remove them|make sure you have)"
    r"|^and the repository exists\.$"
    r"|^Aborting$"
    r"|^remote: "
)


class GitParser:
    name = "git"

    def classify(self, line: str) -> LineMatch | None:
        for pattern, kind in _ROOT:
            if pattern.match(line):
                return LineMatch(Priority.ROOT, kind)
        if _REMOTE_ERROR.match(line):
            return LineMatch(Priority.ERROR, "git_remote_error")
        if _CONSEQUENCE.match(line):
            return LineMatch(Priority.GENERIC_ERROR, "git_failed")
        return None

    def is_context_before(self, line: str) -> bool:
        return bool(_CONTEXT_BEFORE.match(line))

    def is_context_after(self, line: str) -> bool:
        return bool(_CONTEXT_AFTER.match(line)) and not _REMOTE_ERROR.match(line)
