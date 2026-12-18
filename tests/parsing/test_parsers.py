import pytest

from wtf.parsing import reduce_log
from wtf.parsing.base import Priority, SourceLocation
from wtf.parsing.fallback import FallbackParser
from wtf.parsing.gcc_clang import GccClangParser
from wtf.parsing.git import GitParser
from wtf.parsing.python_traceback import PythonTracebackParser
from wtf.parsing.text import MAX_LINE_CHARS, cap_line, clean_line, split_lines

gcc = GccClangParser()
fallback = FallbackParser()


class TestText:
    def test_strips_colour_codes(self) -> None:
        assert clean_line("\x1b[1;31merror:\x1b[0m bad") == "error: bad"

    def test_strips_osc_hyperlinks(self) -> None:
        assert clean_line("\x1b]8;;https://x.test\x07link\x1b]8;;\x07") == "link"

    def test_progress_redraw_keeps_last_version(self) -> None:
        assert clean_line("10%\r50%\r100% done") == "100% done"

    def test_trailing_carriage_return(self) -> None:
        assert clean_line("windows line\r") == "windows line"

    def test_removes_control_characters_but_keeps_tabs(self) -> None:
        assert clean_line("a\x07b\tc") == "ab\tc"

    def test_split_lines(self) -> None:
        assert split_lines("") == []
        assert split_lines("a\nb\n") == ["a", "b"]
        assert split_lines("a\n\nb") == ["a", "", "b"]

    def test_cap_line_keeps_both_ends(self) -> None:
        line = "S" + "x" * 5000 + "E"
        capped = cap_line(line)
        assert capped.startswith("S") and capped.endswith("E")
        assert "characters omitted" in capped
        assert len(capped) < MAX_LINE_CHARS + 100
        assert cap_line("short") == "short"


class TestGccClang:
    @pytest.mark.parametrize(
        ("line", "priority", "location"),
        [
            (
                "src/a.c:12:5: error: expected ';' before '}' token",
                Priority.ERROR,
                SourceLocation("src/a.c", 12, 5),
            ),
            (
                "include/app.h:1:10: fatal error: x.h: No such file or directory",
                Priority.ROOT,
                SourceLocation("include/app.h", 1, 10),
            ),
            (
                "lib/b.c:7: error: old style without column",
                Priority.ERROR,
                SourceLocation("lib/b.c", 7),
            ),
            (
                "C:\\work\\src\\a.c:3:1: warning: unused [-Wunused]",
                Priority.WARNING,
                SourceLocation("C:\\work\\src\\a.c", 3, 1),
            ),
            (
                "my dir/file name.c:9:2: error: spaces in path",
                Priority.ERROR,
                SourceLocation("my dir/file name.c", 9, 2),
            ),
        ],
    )
    def test_diagnostics(self, line: str, priority: Priority, location: SourceLocation) -> None:
        match = gcc.classify(line)
        assert match is not None
        assert match.priority == priority
        assert match.location == location

    @pytest.mark.parametrize(
        ("line", "priority"),
        [
            ("gcc: fatal error: no input files", Priority.ROOT),
            ("/usr/bin/clang-17: error: no such file or directory: 'x.c'", Priority.ROOT),
            ("clang: error: linker command failed with exit code 1", Priority.GENERIC_ERROR),
            ("collect2: error: ld returned 1 exit status", Priority.GENERIC_ERROR),
            ("/usr/bin/ld: cannot find -lfoo: No such file or directory", Priority.ROOT),
            ("/usr/bin/ld: main.c:(.text+0x9): undefined reference to `foo'", Priority.ROOT),
            ("main.c:(.text+0x9): undefined reference to `foo'", Priority.ROOT),
            ("ld.lld: error: undefined symbol: foo", Priority.ROOT),
            (
                "/usr/bin/ld: a.o: multiple definition of `x'; b.o: first defined here",
                Priority.ROOT,
            ),
            ("Undefined symbols for architecture arm64:", Priority.ROOT),
            ("ld: symbol(s) not found for architecture arm64", Priority.GENERIC_ERROR),
            ("make: *** [Makefile:12: build/main.o] Error 1", Priority.GENERIC_ERROR),
            ("make[2]: *** [src/Makefile:40: all] Error 2", Priority.GENERIC_ERROR),
            ("ninja: build stopped: subcommand failed.", Priority.GENERIC_ERROR),
            ("FAILED: src/net/socket.c.o", Priority.GENERIC_ERROR),
        ],
    )
    def test_driver_linker_and_build_tool_lines(self, line: str, priority: Priority) -> None:
        match = gcc.classify(line)
        assert match is not None
        assert match.priority == priority

    @pytest.mark.parametrize(
        "line",
        [
            "src/a.c:4:5: note: declared here",
            "/usr/bin/ld: build/main.o: in function `main':",
            "In file included from src/main.c:3:",
            "gcc -Wall -Werror -c main.c",
            "[12/300] Building C object src/a.c.o",
        ],
    )
    def test_not_findings(self, line: str) -> None:
        assert gcc.classify(line) is None

    @pytest.mark.parametrize(
        "line",
        [
            "In file included from src/main.c:3:",
            "                 from include/app.h:2,",
            "src/net/socket.c: In function 'open_socket':",
            "src/net/socket.c: In function \u2018open_socket\u2019:",
            "/usr/bin/ld: build/main.o: in function `main':",
        ],
    )
    def test_context_before(self, line: str) -> None:
        assert gcc.is_context_before(line)

    @pytest.mark.parametrize(
        "line",
        [
            "   42 |     tokn = next_token(p);",
            "      |     ^~~~",
            "        ^",
            ">>> referenced by main.c:5",
            "compilation terminated.",
            "1 warning and 1 error generated.",
            "src/a.c:4:5: note: declared here",
        ],
    )
    def test_context_after(self, line: str) -> None:
        assert gcc.is_context_after(line)


class TestFallback:
    @pytest.mark.parametrize(
        "line",
        [
            "Error: something broke",
            "FATAL: cannot continue",
            "Build failed in 3s",
            "bash: foo: command not found",
            "cp: cannot stat 'x': No such file or directory",
            "OSError: [Errno 98] Address already in use",
            "ModuleNotFoundError: No module named 'requests'",
            "Traceback (most recent call last):",
            "npm ERR! code ERESOLVE",
            "E: Unable to locate package foo",
            "thread 'main' panicked at src/main.rs:2:5",
            "Segmentation fault (core dumped)",
            "2 errors, 0 warnings",
        ],
    )
    def test_errors(self, line: str) -> None:
        match = fallback.classify(line)
        assert match is not None
        assert match.priority == Priority.GENERIC_ERROR

    @pytest.mark.parametrize("line", ["warning: deprecated", "npm WARN old lockfile", "W: no key"])
    def test_warnings(self, line: str) -> None:
        match = fallback.classify(line)
        assert match is not None
        assert match.priority == Priority.WARNING

    @pytest.mark.parametrize(
        "line",
        [
            "Build finished with 0 errors and 0 warnings.",
            "Tests: 10 passed, 0 failed",
            "errors: 0",
            "no errors found",
            "gcc -Wall -Werror -Wno-error=unused -c main.c",
            "pytest --maxfail=1",
            "npm ERR!",
            "Compiling serde v1.0.200",
            "",
        ],
    )
    def test_not_problems(self, line: str) -> None:
        assert fallback.classify(line) is None


class TestPython:
    python = PythonTracebackParser()

    @pytest.mark.parametrize(
        "line",
        [
            "ModuleNotFoundError: No module named 'requests'",
            "KeyError: 'database'",
            "app.errors.ConfigError: missing database section",
            "json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)",
            "KeyboardInterrupt",
            "SystemExit: 2",
        ],
    )
    def test_exception_lines_are_root_causes(self, line: str) -> None:
        match = self.python.classify(line)
        assert match is not None
        assert match.priority == Priority.ROOT

    def test_pytest_error_line(self) -> None:
        match = self.python.classify("E       AssertionError: assert 1 == 2")
        assert match is not None
        assert match.priority == Priority.ERROR

    def test_warning_has_location(self) -> None:
        match = self.python.classify("app/main.py:7: DeprecationWarning: use new_api()")
        assert match is not None
        assert match.priority == Priority.WARNING
        assert match.location == SourceLocation("app/main.py", 7)

    @pytest.mark.parametrize(
        "line",
        [
            "Traceback (most recent call last):",
            '  File "/x/app.py", line 3, in <module>',
            "  Error: an indented message is not an exception line",
            "Error: plain text",
            "ValueError in the middle of a sentence",
        ],
    )
    def test_not_findings(self, line: str) -> None:
        assert self.python.classify(line) is None

    @pytest.mark.parametrize(
        "line",
        [
            "Traceback (most recent call last):",
            '  File "/x/app.py", line 3, in <module>',
            "    import requests",
            "           ~~~~^^^^",
            "During handling of the above exception, another exception occurred:",
            "The above exception was the direct cause of the following exception:",
        ],
    )
    def test_context_before(self, line: str) -> None:
        assert self.python.is_context_before(line)


class TestGit:
    git = GitParser()

    @pytest.mark.parametrize(
        ("line", "kind"),
        [
            (" ! [rejected]        main -> main (non-fast-forward)", "git_push_rejected"),
            (" ! [remote rejected] main -> main (pre-receive hook declined)", "git_push_rejected"),
            ("CONFLICT (content): Merge conflict in src/a.py", "git_merge_conflict"),
            ("CONFLICT (modify/delete): b.txt deleted in HEAD", "git_merge_conflict"),
            ("git@github.com: Permission denied (publickey).", "git_auth"),
            ("fatal: not a git repository (or any of the parent directories): .git", "git_fatal"),
            ("error: pathspec 'feature' did not match any file(s) known to git", "git_error"),
            ("error: src refspec main does not match any", "git_error"),
            (
                "error: Your local changes to the following files would be overwritten by merge:",
                "git_error",
            ),
        ],
    )
    def test_root_causes(self, line: str, kind: str) -> None:
        match = self.git.classify(line)
        assert match is not None
        assert match.priority == Priority.ROOT
        assert match.kind == kind

    @pytest.mark.parametrize(
        "line",
        [
            "error: failed to push some refs to 'github.com:x/y.git'",
            "fatal: Could not read from remote repository.",
            "Automatic merge failed; fix conflicts and then commit the result.",
        ],
    )
    def test_consequences(self, line: str) -> None:
        match = self.git.classify(line)
        assert match is not None
        assert match.priority == Priority.GENERIC_ERROR

    def test_remote_error(self) -> None:
        match = self.git.classify("remote: error: GH006: Protected branch update failed")
        assert match is not None
        assert match.priority == Priority.ERROR

    @pytest.mark.parametrize(
        "line",
        [
            "error: could not compile `app` due to 2 previous errors",  # cargo, not git
            "hint: Updates were rejected because the tip of your branch is behind",
            "Auto-merging src/a.py",
        ],
    )
    def test_not_findings(self, line: str) -> None:
        assert self.git.classify(line) is None

    @pytest.mark.parametrize("line", ["hint: use 'git pull'", "\tsrc/a.py", "Aborting"])
    def test_context_after(self, line: str) -> None:
        assert self.git.is_context_after(line)


def test_cargo_error_log_is_not_claimed_by_git() -> None:
    text = (
        "   Compiling app v0.1.0\n"
        "error[E0425]: cannot find value `x` in this scope\n"
        "error: could not compile `app` due to 1 previous error\n"
    )
    context = reduce_log(text).context
    assert context.parser_name == "fallback"
    assert "error[E0425]: cannot find value `x` in this scope" in context.evidence_lines
