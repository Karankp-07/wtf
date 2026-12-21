import pytest

from wtf.core.text import MAX_LINE_CHARS, cap_line, clean_line, clean_text, split_lines


def test_strips_colour_codes() -> None:
    assert clean_line("\x1b[1;31merror:\x1b[0m bad") == "error: bad"


def test_strips_osc_hyperlinks() -> None:
    assert clean_line("\x1b]8;;https://x.test\x07link\x1b]8;;\x07") == "link"


def test_progress_redraw_keeps_last_version() -> None:
    assert clean_line("10%\r50%\r100% done") == "100% done"


def test_trailing_carriage_return() -> None:
    assert clean_line("windows line\r") == "windows line"


def test_removes_control_characters_but_keeps_tabs() -> None:
    assert clean_line("a\x07b\tc") == "ab\tc"


def test_split_lines() -> None:
    assert split_lines("") == []
    assert split_lines("a\nb\n") == ["a", "b"]
    assert split_lines("a\n\nb") == ["a", "", "b"]


def test_cap_line_keeps_both_ends() -> None:
    line = "S" + "x" * 5000 + "E"
    capped = cap_line(line)
    assert capped.startswith("S") and capped.endswith("E")
    assert "characters omitted" in capped
    assert len(capped) < MAX_LINE_CHARS + 100
    assert cap_line("short") == "short"


@pytest.mark.parametrize(
    "raw",
    [
        "pass\x1b[1mword",
        "pass\x9b31mword",  # the one-character form of ESC [
        "pass\x85word",
        "pass\u200bword",  # zero-width space
        "pass\u202eword",  # text direction override
        "pass\u2028word",  # a line break for str.splitlines, not for a terminal
    ],
)
def test_invisible_characters_are_removed(raw: str) -> None:
    assert clean_line(raw) == "password"
    assert len(clean_text(raw).splitlines()) == 1


def test_clean_text_keeps_the_line_structure() -> None:
    assert clean_text("a\x1b[0m\n\nb\r\n") == "a\n\nb"
