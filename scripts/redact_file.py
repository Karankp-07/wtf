"""Show what redaction does to a file.

Usage: python scripts/redact_file.py FILE [--mask-paths] [--no-entropy]

Prints the redacted text, then one line per finding (kind, layer, line,
length) on stderr. Secret values are never printed. A development tool.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

from wtf.privacy import RedactionConfig, Redactor, summarize


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show what redaction does to a file.")
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--mask-paths", action="store_true", help="also mask home and project paths"
    )
    parser.add_argument("--no-entropy", action="store_true", help="skip the random-string check")
    args = parser.parse_args(argv)

    config = dataclasses.replace(
        RedactionConfig.for_current_user(mask_paths=args.mask_paths),
        entropy=not args.no_entropy,
    )
    text = args.file.read_bytes().decode("utf-8", errors="replace")
    result = Redactor(config).redact(text)

    sys.stdout.write(result.text)
    if result.text and not result.text.endswith("\n"):
        sys.stdout.write("\n")
    sys.stderr.write(f"[privacy] {summarize(result.findings)}\n")
    for finding in result.findings:
        sys.stderr.write(
            f"[privacy]   line {finding.line}: {finding.label} "
            f"({finding.detector}, {finding.length} characters)\n"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
