import time

import pytest

from wtf.core.errors import ValidationError
from wtf.parsing import reduce_log
from wtf.parsing.reducer import MAX_EVIDENCE_LINES, MIN_MAX_BYTES


def test_empty_input() -> None:
    reduction = reduce_log("")
    context = reduction.context
    assert context.reduced_text == ""
    assert context.evidence_lines == ()
    assert context.parser_name == "fallback"
    assert context.original_bytes == 0
    assert reduction.findings == ()


def test_identical_lines_are_collapsed_with_a_count() -> None:
    text = "start\n" + "Retrying connection...\n" * 50 + "Error: gave up\n"
    reduced = reduce_log(text).context.reduced_text
    assert reduced.count("Retrying connection...") == 1
    assert "[previous line repeated 49 more times]" in reduced
    assert "Error: gave up" in reduced


def test_progress_lines_are_collapsed() -> None:
    text = "".join(f"Downloading layer {i}/200\n" for i in range(1, 201)) + "Error: disk full\n"
    context = reduce_log(text).context
    # The first and last line of the run are kept; the middle becomes a marker.
    assert "Downloading layer 1/200" in context.reduced_text
    assert "[198 similar lines omitted]" in context.reduced_text
    assert "Downloading layer 100/200" not in context.reduced_text
    assert "Downloading layer 200/200" in context.reduced_text
    assert context.evidence_lines == ("Error: disk full",)
    assert context.reduction_ratio > 0.9


def test_similar_error_lines_are_never_merged() -> None:
    text = "".join(f"src/a.c:{i}:1: error: bad thing {i}\n" for i in range(1, 6))
    context = reduce_log(text).context
    for i in range(1, 6):
        assert f"src/a.c:{i}:1: error: bad thing {i}" in context.evidence_lines


def test_omitted_lines_are_marked() -> None:
    text = "".join(f"step {i} ok\n" for i in range(100)) + "Error: boom\n" + "cleanup\n"
    reduced = reduce_log(text).context.reduced_text
    assert "[98 similar lines omitted]" in reduced
    assert "Error: boom" in reduced


def test_small_logs_are_kept_whole() -> None:
    text = "one\ntwo\nError: three\nfour\nfive\nsix\n"
    context = reduce_log(text).context
    assert context.reduced_text == text.rstrip("\n")
    assert "omitted" not in context.reduced_text


def test_findings_carry_locations() -> None:
    text = "noise\nsrc/a.c:3:7: error: oops\n"
    reduction = reduce_log(text)
    finding = next(f for f in reduction.findings if f.kind == "compiler_error")
    assert finding.line_no == 2
    assert finding.location is not None
    assert (finding.location.file, finding.location.line, finding.location.column) == (
        "src/a.c",
        3,
        7,
    )


def test_budget_is_respected_and_first_error_kept() -> None:
    lines = [f"src/f{i}.c:{i}:1: error: problem number {i} " + "x" * 80 for i in range(1, 2001)]
    text = "\n".join(lines) + "\n"
    reduction = reduce_log(text, max_bytes=4096)
    context = reduction.context
    assert context.reduced_bytes <= 4096
    assert lines[0] in context.evidence_lines
    assert len(context.evidence_lines) <= MAX_EVIDENCE_LINES
    assert reduction.omitted_errors > 0
    assert context.truncated  # error lines were left out
    assert "more error lines" in context.reduced_text


def test_root_cause_beats_earlier_generic_errors() -> None:
    text = "Error: first generic\n" * 3 + "x.h:1:1: fatal error: y.h: No such file or directory\n"
    context = reduce_log(text).context
    assert context.evidence_lines[0] == "x.h:1:1: fatal error: y.h: No such file or directory"


def test_without_findings_the_tail_is_kept() -> None:
    text = "".join(f"line {i}: all good {'.' * (i % 7)}\n" for i in range(500))
    context = reduce_log(text).context
    assert context.evidence_lines == ()
    assert "line 499" in context.reduced_text
    assert "line 0:" not in context.reduced_text


def test_huge_line_is_capped() -> None:
    text = "Error: " + "A" * 100_000 + "\n"
    context = reduce_log(text).context
    assert context.reduced_bytes < 2000
    assert "characters omitted" in context.evidence_lines[0]


def test_source_truncation_is_carried_through() -> None:
    context = reduce_log("Error: x\n", source_truncated=True, original_bytes=5_000_000).context
    assert context.truncated
    assert context.original_bytes == 5_000_000


def test_warnings_are_capped_when_errors_exist() -> None:
    text = "".join(f"src/w{i}.c:{i}:1: warning: careful {i}\n" for i in range(1, 51))
    text += "src/e.c:1:1: error: real problem\n"
    reduction = reduce_log(text)
    warning_evidence = [e for e in reduction.context.evidence_lines if "warning" in e]
    assert len(warning_evidence) <= 5
    assert reduction.context.evidence_lines[0] == "src/e.c:1:1: error: real problem"
    assert reduction.omitted_warnings >= 45
    assert not reduction.context.truncated  # only warnings were dropped


def test_max_bytes_minimum() -> None:
    with pytest.raises(ValidationError):
        reduce_log("x", max_bytes=MIN_MAX_BYTES - 1)


def test_a_very_long_line_is_fast() -> None:
    start = time.perf_counter()
    reduce_log("ld: " + "library " * 100_000)
    assert time.perf_counter() - start < 5.0
