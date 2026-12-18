import pytest

from wtf.parsing.base import Priority, SourceLocation
from wtf.parsing.fallback import FallbackParser
from wtf.parsing.gcc_clang import GccClangParser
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
