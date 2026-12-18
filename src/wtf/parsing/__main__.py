"""Developer demo: show how a log file is reduced.

Usage: python -m wtf.parsing FILE [--max-bytes N]

This is not part of the `wtf` command line; `wtf diagnose` arrives in M6.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from wtf.parsing.reducer import DEFAULT_MAX_BYTES, reduce_log


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m wtf.parsing")
    parser.add_argument("file", type=Path)
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    args = parser.parse_args(argv)

    text = args.file.read_bytes().decode("utf-8", errors="replace")
    reduction = reduce_log(text, reference=args.file.name, max_bytes=args.max_bytes)
    context = reduction.context

    print(f"parser:     {context.parser_name}")
    print(
        f"size:       {context.original_bytes} -> {context.reduced_bytes} bytes "
        f"(reduction ratio {context.reduction_ratio:.2f})"
    )
    print(
        f"findings:   {len(reduction.findings)} "
        f"({reduction.omitted_errors} errors and {reduction.omitted_warnings} warnings "
        "not shown)"
    )
    print(f"truncated:  {context.truncated}")
    print("evidence:")
    for line in context.evidence_lines or ("(none)",):
        print(f"  {line}")
    print("reduced text:")
    for line in context.reduced_text.splitlines():
        print(f"  | {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
