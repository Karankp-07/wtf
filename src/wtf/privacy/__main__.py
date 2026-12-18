"""Developer demo: show what redaction does to a file.

Usage: python -m wtf.privacy FILE [--mask-paths] [--no-entropy]

Prints the redacted text, then one line per finding (kind, layer, line,
length). Secret values are never printed. Not part of the `wtf` command line.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from wtf.privacy.redactor import RedactionConfig, Redactor, summarize


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m wtf.privacy")
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--mask-paths", action="store_true", help="also mask home and project paths"
    )
    parser.add_argument("--no-entropy", action="store_true", help="skip the random-string check")
    args = parser.parse_args(argv)

    base = RedactionConfig.for_current_user(mask_paths=args.mask_paths)
    config = RedactionConfig(
        entropy=not args.no_entropy,
        mask_paths=base.mask_paths,
        home_dir=base.home_dir,
        username=base.username,
        project_dir=base.project_dir,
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
