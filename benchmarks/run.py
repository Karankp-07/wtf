"""Measure WTF on the labelled cases in this folder and print Markdown tables.

    python -m benchmarks.run            all measurements
    python -m benchmarks.run --misses   accuracy only, listing every wrong case

Run it from the repository root. What each number means, its limits and the
published results are in docs/benchmarks.md.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
import tracemalloc
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from tests.privacy.synthetic import render
from wtf import __version__
from wtf.capture import BoundedCapture, run_command
from wtf.config import Config
from wtf.core.text import clean_text
from wtf.diagnosis import diagnose, load_builtin_rules
from wtf.parsing import reduce_log
from wtf.pipeline import make_redactor

FOLDER = Path(__file__).parent
# Two sets of cases, failures_N.json and redaction_N.json.
SETS = (1, 2)
# A leak is any fragment of a secret this long, not only the whole value.
FRAGMENT_CHARS = 8
CASE_REPEATS = 20
LARGE_LOG_REPEATS = 10
CAPTURE_REPEATS = 30
LARGE_LOG_BYTES = (100_000, 1_000_000, 10_000_000)
CAPTURE_BYTES = (0, 1_000_000)

RULES = load_builtin_rules()
REDACTOR = make_redactor(Config())


@dataclass
class Accuracy:
    """Counts for one corpus, and a line for every case that went wrong."""

    counts: dict[str, tuple[int, int]] = field(default_factory=dict)
    misses: dict[str, str] = field(default_factory=dict)

    def add(self, metric: str, hit: bool) -> None:
        hits, total = self.counts.get(metric, (0, 0))
        self.counts[metric] = (hits + hit, total + 1)


def _redact(text: str) -> str:
    return REDACTOR.redact(clean_text(text)).text


def load_cases(kind: str, number: int) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FOLDER / f"{kind}_{number}.json").read_text("utf-8"))
    return data


def measure_diagnosis(number: int) -> Accuracy:
    result = Accuracy()
    for case in load_cases("failures", number)["cases"]:
        context = reduce_log(_redact("\n".join(case["output"]))).context
        found = diagnose(context, RULES)
        actual = found[0].rule_id if found else None
        expected = case["rule"]
        problems = []

        if actual != expected:
            problems.append(f"expected {expected}, got {actual}")
        if actual is not None:
            result.add("Rule precision", actual == expected)
        if expected is not None:
            result.add("Rule recall", actual == expected)
        else:
            result.add("No diagnosis when none applies", actual is None)
        if actual is not None and actual == expected and case["mentions"] is not None:
            named = case["mentions"] in found[0].root_cause
            result.add("Names the right port, module, file, ...", named)
            if not named:
                problems.append(f"does not name {case['mentions']}: {found[0].root_cause}")

        root_cause = case["root_cause"].rstrip()
        kept = root_cause in context.reduced_text.splitlines()
        listed = root_cause in context.evidence_lines
        result.add("Root-cause line kept by reduction", kept)
        result.add("Root-cause line listed as evidence", listed)
        if not listed:
            problems.append("root cause not evidence" if kept else "root cause lost")
        if problems:
            result.misses[case["id"]] = "; ".join(problems)
    return result


def _leaks(secret: str, text: str) -> bool:
    size = min(FRAGMENT_CHARS, len(secret))
    return any(secret[i : i + size] in text for i in range(len(secret) - size + 1))


def measure_redaction(number: int) -> Accuracy:
    result = Accuracy()
    cases = load_cases("redaction", number)
    for case in cases["positive"]:
        text, secrets = render(case["id"], case["template"], case["secrets"])
        redaction = REDACTOR.redact(clean_text(text))
        for _ in redaction.findings:
            result.add("Redaction precision", True)
        for name, value in secrets.items():
            # The prefix is public; only the random part is secret.
            body = value.removeprefix(case["secrets"][name].get("prefix", ""))
            leaked = _leaks(body, redaction.text)
            result.add("Redaction recall", not leaked)
            if leaked:
                result.misses[case["id"]] = f"{name} leaked: {case['template']!r}"
    for index, text in enumerate(cases["negative"]):
        redaction = REDACTOR.redact(clean_text(text))
        for _ in redaction.findings:
            result.add("Redaction precision", False)
        result.add("Harmless text left unchanged", not redaction.findings)
        if redaction.findings:
            result.misses[f"negative_{index}"] = f"{text!r} became {redaction.text!r}"
    return result


def _milliseconds(action: Callable[[], object]) -> float:
    start = time.perf_counter()
    action()
    return (time.perf_counter() - start) * 1000


def _p50_p95(samples: Sequence[float]) -> str:
    """Nearest-rank percentiles."""
    ordered = sorted(samples)
    p50, p95 = (ordered[-(-len(ordered) * percent // 100) - 1] for percent in (50, 95))
    return f"{p50:.2f} | {p95:.2f}"


def _stage_samples(texts: Sequence[str], repeats: int) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {"redact": [], "reduce": [], "match rules": []}
    for text in texts:
        redacted = _redact(text)
        context = reduce_log(redacted).context
        for _ in range(repeats):
            samples["redact"].append(_milliseconds(partial(_redact, text)))
            samples["reduce"].append(_milliseconds(partial(reduce_log, redacted)))
            samples["match rules"].append(_milliseconds(partial(diagnose, context, RULES)))
    return samples


def large_log(size: int) -> str:
    """Build output of about `size` bytes with one compiler error in the middle."""
    line = "[{0}/99999] Building C object src/module_{0}.c.o in {1} ms\n"
    lines: list[str] = []
    total = 0
    while total < size:
        lines.append(line.format(len(lines), len(lines) * 7919 % 1000))
        total += len(lines[-1])
    lines.insert(
        len(lines) // 2, "src/net.c:10:5: fatal error: zlib.h: No such file or directory\n"
    )
    return "".join(lines)


def _captured(log: str, limit: int) -> str:
    """The part of `log` that `wtf run` would keep."""
    capture = BoundedCapture(limit)
    capture.add(log.encode("utf-8"))
    return capture.text()


def _capture_samples(size: int) -> dict[str, list[float]]:
    """Time a command that prints `size` bytes, run directly and through WTF."""
    script = f"import sys; sys.stdout.write(('x' * 79 + '\\n') * {size // 80})"
    argv = [sys.executable, "-c", script]
    samples: dict[str, list[float]] = {"direct": [], "through WTF": []}
    for _ in range(CAPTURE_REPEATS):  # interleaved, so drift affects both alike
        direct = partial(subprocess.run, argv, capture_output=True, check=True)
        samples["direct"].append(_milliseconds(direct))
        samples["through WTF"].append(_milliseconds(partial(run_command, argv)))
    return samples


def _peak_memory_mib(text: str) -> float:
    tracemalloc.start()
    diagnose(reduce_log(_redact(text)).context, RULES)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak / 2**20


def print_accuracy(title: str, accuracy: Accuracy, *, list_misses: bool) -> None:
    print(f"\n## {title}\n\n| Metric | Result | Count |\n|---|---|---|")
    for metric, (hits, total) in accuracy.counts.items():
        print(f"| {metric} | {hits / total:.1%} | {hits} / {total} |")
    if list_misses:
        print()
        for case, problem in accuracy.misses.items():
            print(f"* {case}: {problem}")


def print_performance() -> None:
    texts = [
        "\n".join(case["output"])
        for number in SETS
        for case in load_cases("failures", number)["cases"]
    ]
    print("\n## Latency\n\n| Stage | Input | Samples | p50 ms | p95 ms |\n|---|---|---|---|---|")
    for stage, samples in _stage_samples(texts, CASE_REPEATS).items():
        print(f"| {stage} | {len(texts)} cases | {len(samples)} | {_p50_p95(samples)} |")
    logs = {size: large_log(size) for size in LARGE_LOG_BYTES}
    limit = Config().max_output_bytes
    for size, log in logs.items():
        for stage, samples in _stage_samples([_captured(log, limit)], LARGE_LOG_REPEATS).items():
            print(f"| {stage} | {size:,} byte log | {len(samples)} | {_p50_p95(samples)} |")
    for size in CAPTURE_BYTES:
        for way, samples in _capture_samples(size).items():
            print(
                f"| run a command {way} | {size:,} bytes printed | {len(samples)} "
                f"| {_p50_p95(samples)} |"
            )

    print("\n## Large logs\n")
    print("| Log bytes | Bytes analysed | Reduced bytes | Reduction | Diagnosis | Peak MiB |")
    print("|---|---|---|---|---|---|")
    for log in logs.values():
        text = _captured(log, limit)
        context = reduce_log(_redact(text)).context
        found = diagnose(context, RULES)
        print(
            f"| {len(log):,} | {len(text):,} | {context.reduced_bytes:,} "
            f"| {1 - context.reduced_bytes / len(log):.1%} "
            f"| {found[0].rule_id if found else 'none'} | {_peak_memory_mib(text):.1f} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m benchmarks.run")
    parser.add_argument("--misses", action="store_true", help="accuracy only, with every miss")
    args = parser.parse_args()

    print(f"WTF {__version__}, Python {platform.python_version()}, {platform.platform()}")
    print(f"{platform.processor()}, {os.cpu_count()} logical CPUs")
    for number in SETS:
        diagnosis = measure_diagnosis(number)
        print_accuracy(f"Diagnosis, set {number}", diagnosis, list_misses=args.misses)
        redaction = measure_redaction(number)
        print_accuracy(f"Redaction, set {number}", redaction, list_misses=args.misses)
    if not args.misses:
        print_performance()


if __name__ == "__main__":
    main()
