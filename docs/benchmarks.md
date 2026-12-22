# Benchmarks

```sh
python -m benchmarks.run            # everything, about a minute
python -m benchmarks.run --misses   # accuracy only, listing every wrong case
```

Run it from the repository root with the development install.

## Cases

`benchmarks/` holds two sets of labelled cases:

| | Set 1 | Set 2 |
|---|---|---|
| Failures one of the 11 rules should explain | 65 | 42 |
| Other failures, where no rule should match | 35 | 18 |
| Texts with secrets (number of secrets) | 50 (64) | 30 (35) |
| Harmless texts that look like secrets | 45 | 30 |

All cases are synthetic. An AI model wrote them from memory of what the real
tools print, with only the rule names and a one-line meaning of each. It did
not see the patterns, the code or the tests, and it did not run WTF. Secrets
are generated when the benchmark runs, so none are stored.

## Accuracy

The sets were used in this order:

1. Set 1 was run once, and its score recorded.
2. The rules, parsers and redaction were changed to fix the gaps it showed.
3. Set 2 was written, run once, and its score recorded (commit `c23456a`).
4. The gaps set 2 showed were fixed too.

**The first-run columns estimate accuracy on new failures. The "now" columns
do not:** the rules have been tuned on both sets since, so they only show that
solved cases stay solved.

| Metric | Set 1, first run | Set 2, first run | Set 1, now | Set 2, now |
|---|---|---|---|---|
| Rule precision | 54 / 58 (93%) | 33 / 33 (100%) | 65 / 67 | 42 / 42 |
| Rule recall | 54 / 65 (83%) | 33 / 42 (79%) | 65 / 65 | 42 / 42 |
| Names the right port, module, file, ... | 50 / 53 (94%) | 27 / 33 (82%) | 63 / 64 | 41 / 42 |
| No diagnosis when none applies | 31 / 35 (89%) | 18 / 18 (100%) | 33 / 35 | 18 / 18 |
| Root-cause line kept by reduction | 99 / 100 (99%) | 60 / 60 (100%) | 100 / 100 | 60 / 60 |
| Root-cause line listed as evidence | 87 / 100 (87%) | 57 / 60 (95%) | 98 / 100 | 59 / 60 |
| Redaction recall | 55 / 64 (86%) | 28 / 35 (80%) | 64 / 64 | 34 / 35 |
| Redaction precision | 51 / 56 (91%) | 27 / 31 (87%) | 59 / 59 | 30 / 30 |
| Harmless text left unchanged | 40 / 45 (89%) | 26 / 30 (87%) | 45 / 45 | 30 / 30 |

The scoring was corrected after the first runs, and the first-run columns use
the corrected scoring: trailing spaces are ignored (one case in each set), and
the expected answer of one set 1 case is now `80` rather than `0.0.0.0:80`.

What the metrics mean:

* **Rule precision:** of the cases that got a diagnosis, how many had the right
  rule first.
* **Rule recall:** of the cases a rule should explain, how many had it first.
* **Names the right ...:** of the correct diagnoses, how many named the thing
  that has to be fixed.
* **Redaction recall:** secrets of which no 8-character fragment survives. A fixed prefix such as
  `ghp_` does not count, because it is not secret.
* **Redaction precision:** redactions made in texts with secrets, out of all
  redactions. An extra redaction beside a real secret is not counted as wrong.

`tests/test_benchmarks.py` lists the cases that are still wrong and fails when
any other case breaks.

## Latency

Milliseconds. Percentiles are nearest-rank, over every sample. Redact and reduce
had one warm-up call per input. The 160 cases ran 20 times each, the logs 10.

| Stage | Input | p50 | p95 |
|---|---|---|---|
| Redact | the 160 cases | 0.28 | 1.78 |
| Reduce | the 160 cases | 0.16 | 1.07 |
| Match rules | the 160 cases | 0.21 | 0.66 |
| Redact | 100 kB log | 68 | 71 |
| Reduce | 100 kB log | 42 | 43 |
| Match rules | 100 kB log | 0.23 | 0.27 |
| Redact | 1 MB log | 628 | 655 |
| Reduce | 1 MB log | 377 | 412 |
| Match rules | 1 MB log | 0.23 | 0.27 |
| Redact | 10 MB log, first cut to 2 MiB | 1309 | 1347 |
| Reduce | 10 MB log, first cut to 2 MiB | 705 | 740 |
| Match rules | 10 MB log, first cut to 2 MiB | 0.21 | 0.25 |

Analysis only happens after a command has ended. While it runs, WTF only
captures its output. A Python process that prints a fixed amount, run 30 times
each way:

| Output | Directly, p50 / p95 | Through WTF, p50 / p95 |
|---|---|---|
| Nothing | 40.2 / 46.7 | 40.5 / 43.4 |
| 1 MB | 47.6 / 51.6 | 46.4 / 52.1 |

The difference is smaller than the variation between runs. This leaves out the
start of the `wtf` program itself.

## Large logs

Generated build logs with one compiler error in the middle:

| Log | Analysed | Reduced to | Diagnosed | Peak memory |
|---|---|---|---|---|
| 100 kB | all | 348 bytes | yes | 0.4 MiB |
| 1 MB | all | 358 bytes | yes | 4.0 MiB |
| 10 MB | 2 MiB | 447 bytes | **no** | 8.3 MiB |

The last log shows the cost of bounded capture: WTF keeps the first quarter and
the last three quarters of 2 MiB, so an error in the dropped middle is lost.
`--max-output-bytes` raises the limit.

Memory is what Python allocated during analysis, measured with `tracemalloc`.
It leaves out the interpreter and the input text.

## Setup

Measured on 2026-12-22 with WTF 0.1.0 on an Intel Core i7-13700HX with 16 GB of
memory, Windows 11, Python 3.10.11.

## Not measured

* The local model: neither its accuracy nor its latency.
* Real logs from real projects. Expect lower accuracy than on synthetic ones.
* How often a fix works.
* Speed on Linux.
