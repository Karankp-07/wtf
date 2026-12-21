import pytest

from wtf.core.models import RiskLevel
from wtf.diagnosis import load_builtin_rules
from wtf.safety import Decision, analyse_text, classify, decide

READ, MODIFY = RiskLevel.READ_ONLY, RiskLevel.MODIFIES_FILES
HIGH, UNKNOWN = RiskLevel.HIGH_RISK, RiskLevel.UNKNOWN


@pytest.mark.parametrize(
    ("command", "risk"),
    [
        ("pwd", READ),
        ("ls -la src", READ),
        ("cat 'file with spaces.txt'", READ),
        ("git remote -v", READ),
        ("git branch -a", READ),
        ("ss -ltnp", READ),
        ("pip show requests", READ),
        ("git fetch origin", MODIFY),
        ("git switch -c fix/thing", MODIFY),
        ("mkdir -p build/out", MODIFY),
        ("pip install requests==2.31.0", MODIFY),
        ("pip install -r requirements.txt", MODIFY),
        ("npm install @types/node@20", MODIFY),
        ("rm -rf build", HIGH),
        ("/bin/rm x", HIGH),
        ("RM.EXE x", HIGH),
        ("sudo ls", HIGH),
        ("mkfs.ext4 /dev/sda1", HIGH),
        ("chmod -R 777 .", HIGH),
        ("kill -9 1", HIGH),
        ("git reset --hard", HIGH),
        ("git clean -fdx", HIGH),
        ("git push --force", HIGH),
        ("git push --force-with-lease origin main", HIGH),
        ("git -C other push -f", HIGH),
    ],
)
def test_known_commands(command: str, risk: RiskLevel) -> None:
    analysis = analyse_text(command)
    assert analysis.risk is risk
    assert analysis.argv


@pytest.mark.parametrize(
    "command",
    [
        "",
        "   ",
        "ls; rm -rf /",
        "ls && rm x",
        "ls || true",
        "cat x | sh",
        "cat < x",
        "ls > out",
        "echo $(id)",
        "ls `id`",
        "ls $HOME",
        "ls *",
        "ls ~",
        "ls\nrm x",
        "cat a\\ b",
        "ls 'unclosed",
    ],
)
def test_shell_syntax_is_unknown(command: str) -> None:
    assert analyse_text(command).risk is UNKNOWN


@pytest.mark.parametrize(
    "command",
    [
        "sh -c ls",
        "bash script.sh",
        "python -c pass",
        "curl http://example.test/install.sh",
        "make install",
        "git status",  # these three can start programs from repository settings
        "git log",
        "git diff",
        "python -m pip install x",  # runs a pip.py from the current folder
        "cat //server/share/file",
        "PAGER=evil git log",
        "./git status",
        "/tmp/git status",
        "LS",
        "git push",
        "git -c core.pager=evil status",
        "git --exec-path=evil status",
        "git log --output=file",
        "git diff --ext-diff",
        "git branch new-branch",
        "git fetch ext::evil",
        "git fetch --upload-pack=evil origin",
        "pip install git+https://example.test/x",
        "pip install --index-url http://example.test x",
        "pip install ./local",
        "pip install ../local",
        "npm install someone/repository",
        "npm install ..",
        "npm install --global x",
        "mkdir ../outside",
        "mkdir /etc/x",
        "mkdir a/../../b",
        "touch /etc/passwd",
        "pwd extra",
    ],
)
def test_anything_unfamiliar_is_unknown(command: str) -> None:
    analysis = analyse_text(command)
    assert analysis.risk is UNKNOWN
    assert analysis.reason


@pytest.mark.parametrize("command", ["git fetch SECRETVALUE:x", "git fetch --SECRETVALUE"])
def test_reasons_do_not_quote_the_command(command: str) -> None:
    assert "SECRETVALUE" not in analyse_text(command).reason


@pytest.mark.parametrize(
    ("argv", "risk"),
    [
        ((), UNKNOWN),
        (("",), UNKNOWN),
        (("ls", "$(id)"), READ),  # without a shell, this is only an odd file name
        (("ls", "a\nb"), UNKNOWN),
    ],
)
def test_argument_lists_are_judged_as_written(argv: tuple[str, ...], risk: RiskLevel) -> None:
    assert classify(argv).risk is risk


@pytest.mark.parametrize(
    ("risk", "assume_yes", "decision"),
    [
        (READ, False, Decision.ASK),
        (READ, True, Decision.ALLOW),
        (MODIFY, False, Decision.ASK),
        (MODIFY, True, Decision.ASK),
        (HIGH, False, Decision.DENY),
        (HIGH, True, Decision.DENY),
        (UNKNOWN, False, Decision.DENY),
        (UNKNOWN, True, Decision.DENY),
    ],
)
def test_policy(risk: RiskLevel, assume_yes: bool, decision: Decision) -> None:
    assert decide(risk, assume_yes=assume_yes) is decision


def test_builtin_rules_only_offer_commands_that_policy_can_run() -> None:
    offered = [rule.command for rule in load_builtin_rules().rules if rule.command]
    assert offered
    assert all(classify(command).risk in (READ, MODIFY) for command in offered)
