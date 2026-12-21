"""Conservative risk classification of commands.

This is a policy gate, not a sandbox: it judges how a command is written, not
what the program will do. It knows a deliberately small set of command forms.
Everything else, including any shell syntax, any program given by path and any
option not listed, is classified as unknown, which policy never runs.

Some familiar commands are missing on purpose. `git status`, `git log` and
`git diff` can start programs named in a repository's own settings, and
`python -m pip` runs a `pip.py` from the current folder.

Reasons never quote the command, because its arguments may hold a secret.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass

from wtf.core.models import RiskLevel

# Characters with a meaning to a shell. WTF never uses one, so a command that
# contains them, even quoted, would not do what it appears to do.
_SHELL_SYNTAX = frozenset(";&|<>$`(){}[]*?!~#\\\n\r")

_HIGH_RISK_PROGRAMS = frozenset(
    {
        *("sudo", "su", "doas", "pkexec"),
        *("rm", "rmdir", "shred", "dd", "fdisk", "parted", "wipefs", "mkfs"),
        *("chmod", "chown", "chgrp"),
        *("kill", "pkill", "killall", "shutdown", "reboot", "halt", "poweroff"),
    }
)
_HIGH_RISK_GIT = frozenset({"reset", "clean"})
_FORCE_PUSH_OPTIONS = ("-f", "--force", "--mirror", "--delete", "-d")

# Operand patterns, matched in full.
_PATH = r"(?!//).+"  # on Windows, //host/share is another machine
_NAME = r"[A-Za-z0-9][\w./-]*"
_RELATIVE_PATH = r"(?!.*\.\.)[A-Za-z0-9_.][\w./-]*"
_PIP_REQUIREMENT = r"[A-Za-z0-9][\w.-]*(?:\[[\w,-]+\])?(?:(?:==|>=|<=|~=)[\w.]+)?"
_NPM_PACKAGE = r"(?:@[a-z0-9][\w.-]*/)?[A-Za-z0-9][\w.-]*(?:@[\w.^-]+)?"


@dataclass(frozen=True, slots=True)
class CommandAnalysis:
    # Empty when the text could not be split into arguments.
    argv: tuple[str, ...]
    risk: RiskLevel
    reason: str


@dataclass(frozen=True, slots=True)
class _Form:
    """A known command: its fixed first words, allowed options and operands."""

    words: tuple[str, ...]
    risk: RiskLevel
    options: frozenset[str]
    # Pattern every operand must match in full. None: no operands allowed.
    operand: str | None


def _form(words: str, risk: RiskLevel, options: str = "", operand: str | None = None) -> _Form:
    return _Form(tuple(words.split()), risk, frozenset(options.split()), operand)


_READ = RiskLevel.READ_ONLY
_MODIFY = RiskLevel.MODIFIES_FILES
_PIP_OPTIONS = "-r --requirement -U --upgrade"
_FORMS = (
    _form("pwd", _READ),
    _form("whoami", _READ),
    _form("uname", _READ, "-a -r -s -m"),
    _form("ls", _READ, "-l -a -la -al -lh -lah", _PATH),
    _form("cat", _READ, "", _PATH),
    _form("which", _READ, "-a", _NAME),
    _form("df", _READ, "-h"),
    _form("ss", _READ, "-l -t -n -p -ltnp -tlnp"),
    _form("git remote", _READ, "-v"),
    _form("git branch", _READ, "-a -r -v -vv"),
    _form("python --version", _READ),
    _form("python3 --version", _READ),
    _form("node --version", _READ),
    _form("npm ls", _READ, "--all --depth=0", _NPM_PACKAGE),
    _form("pip list", _READ, "--outdated"),
    _form("pip show", _READ, "", _PIP_REQUIREMENT),
    _form("pip check", _READ),
    _form("docker ps", _READ, "-a"),
    _form("docker images", _READ),
    _form("git fetch", _MODIFY, "--all --prune --tags", _NAME),
    _form("git pull", _MODIFY, "--rebase --ff-only", _NAME),
    _form("git add", _MODIFY, "", _RELATIVE_PATH),
    _form("git stash", _MODIFY),
    _form("git switch", _MODIFY, "-c", _NAME),
    _form("mkdir", _MODIFY, "-p", _RELATIVE_PATH),
    _form("touch", _MODIFY, "", _RELATIVE_PATH),
    _form("pip install", _MODIFY, _PIP_OPTIONS, _PIP_REQUIREMENT),
    _form("pip3 install", _MODIFY, _PIP_OPTIONS, _PIP_REQUIREMENT),
    _form("npm install", _MODIFY, "-D --save-dev", _NPM_PACKAGE),
    _form("npm ci", _MODIFY),
)


def _is_high_risk(argv: Sequence[str]) -> bool:
    program = re.split(r"[/\\]", argv[0])[-1].lower().removesuffix(".exe")
    if program in _HIGH_RISK_PROGRAMS or program.startswith("mkfs."):
        return True
    if program != "git":
        return False
    return any(arg in _HIGH_RISK_GIT for arg in argv[1:2]) or (
        "push" in argv[1:] and any(arg.startswith(_FORCE_PUSH_OPTIONS) for arg in argv)
    )


def classify(argv: Sequence[str]) -> CommandAnalysis:
    """Classify a command that is already split into arguments."""
    argv = tuple(argv)

    def result(risk: RiskLevel, reason: str) -> CommandAnalysis:
        return CommandAnalysis(argv, risk, reason)

    if not argv or not argv[0]:
        return result(RiskLevel.UNKNOWN, "there is no command")
    if _is_high_risk(argv):
        return result(
            RiskLevel.HIGH_RISK,
            "it can delete data, stop processes, or change permissions or privileges",
        )
    form = next((f for f in _FORMS if argv[: len(f.words)] == f.words), None)
    if form is None:
        return result(RiskLevel.UNKNOWN, "it is not one of the commands WTF knows")
    for arg in argv[len(form.words) :]:
        if arg.startswith("-"):
            if arg not in form.options:
                return result(RiskLevel.UNKNOWN, "it uses an option WTF does not know")
        elif form.operand is None or not re.fullmatch(form.operand, arg):
            return result(RiskLevel.UNKNOWN, "it has an argument WTF cannot judge")
    reason = "it only reads" if form.risk is _READ else "it changes files or installs packages"
    return result(form.risk, reason)


def analyse_text(command: str) -> CommandAnalysis:
    """Classify a command given as text, without interpreting any shell syntax."""
    if found := sorted(_SHELL_SYNTAX.intersection(command)):
        shown = " ".join(repr(c)[1:-1] for c in found)
        return CommandAnalysis((), RiskLevel.UNKNOWN, f"it uses shell syntax ({shown})")
    try:
        argv = shlex.split(command)
    except ValueError:
        return CommandAnalysis((), RiskLevel.UNKNOWN, "its quotes do not match")
    return classify(argv)
