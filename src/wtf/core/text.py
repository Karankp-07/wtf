"""Turning raw terminal output into clean, printable text.

Cleaning must come before redaction: a colour code in the middle of a secret
would hide it from the detectors and vanish afterwards.
"""

from __future__ import annotations

import re

# CSI sequences (colours, cursor moves), OSC sequences (titles, links), and
# two-character escapes.
_ANSI = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]"
)
# Control characters other than tab, then invisible characters: zero-width ones,
# text direction overrides, and the Unicode line and paragraph separators.
_CONTROL = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f"
    r"\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]"
)

MAX_LINE_CHARS = 1000
_KEEP_HEAD_CHARS = 600
_KEEP_TAIL_CHARS = 200


def clean_line(raw: str) -> str:
    """The text a terminal would finally show for one line.

    Progress bars redraw a line with carriage returns; only the last version is
    kept. Colour codes and other control characters are removed.
    """
    if "\r" in raw:
        parts = [part for part in raw.split("\r") if part.strip()]
        raw = parts[-1] if parts else ""
    return _CONTROL.sub("", _ANSI.sub("", raw)).rstrip()


def split_lines(text: str) -> list[str]:
    """Split output into cleaned lines. A trailing newline does not add an empty line."""
    if not text:
        return []
    lines = text.split("\n")
    if text.endswith("\n"):
        lines.pop()
    return [clean_line(line) for line in lines]


def clean_text(text: str) -> str:
    """Every line cleaned, keeping the line structure."""
    return "\n".join(split_lines(text))


def cap_line(line: str) -> str:
    """Shorten very long lines (minified files, base64) while keeping both ends."""
    if len(line) <= MAX_LINE_CHARS:
        return line
    omitted = len(line) - _KEEP_HEAD_CHARS - _KEEP_TAIL_CHARS
    return (
        f"{line[:_KEEP_HEAD_CHARS]} [... {omitted} characters omitted ...] "
        f"{line[-_KEEP_TAIL_CHARS:]}"
    )
