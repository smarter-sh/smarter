#!/usr/bin/env python3
"""Triage a Smarter log file: failures, warnings, possible secrets and PII, unprefixed messages and noise.

Usage::

    python3 -I skills/smarter-log-review/scripts/scan-log.py path/to/log.txt [--top 15]

It reads the log as data and prints a report. It never changes anything. The output is a starting
point for a human review, not a verdict: read the lines it points at before you report them.
"""

import argparse
import collections
import dataclasses
import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;]*m|\[[0-9;]*m")
HEADER = re.compile(r"^\[(?P<ts>[\d\- :+]+)\] - (?P<level>[A-Z]+) - (?P<proc>\S+) - (?P<msg>.*)$")
PREFIX = re.compile(r"^(smarter\.[\w.]+|[A-Z]\w+\[\d+\]|-{10,}|\s*$)")
FAILURE = re.compile(
    r"Traceback|Exception|\bError\b|\bfailed\b|Failed|suspended|Response [45]\d\d|HTTP/1\.1 [45]\d\d", re.IGNORECASE
)
NOT_FAILURE = re.compile(r"0 failed|failClosed|\"lastError\": null|ValueError\(|SmarterValueError")

SECRETS = {
    "aws access key": re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"),
    "aws account id": re.compile(r"(?:account[ :]+|arn:aws:[\w-]+:[\w-]*:)(\d{12})\b"),
    "openai-style key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "bearer/token value": re.compile(r"(?i)(?:^|[^a-z])(bearer|token)[\"' :=]+[A-Za-z0-9._-]{12,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "password in url": re.compile(r"://[^:/\s]+:(?!\*+@)[^@\s]+@"),
    "load balancer / cdn host": re.compile(r"\b[\w-]+\.(elb\.[\w-]+\.amazonaws\.com|cloudfront\.net)\b"),
}
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
LLM_PAYLOAD = re.compile(r'"(messages|content|systemRole|defaultSystemRole|judgePrompt)":')
PYWARN = re.compile(r"(\w+Warning): (.*)")


def template(msg: str) -> str:
    """Reduce a message to a template, so that repeats group together."""
    msg = re.sub(r"\[\d{6,}\]|\(\d{6,}\)|id=\d+", "[N]", msg)
    msg = re.sub(r"_[0-9a-f]{32}\b", "_<hash>", msg)
    msg = re.sub(r"\b\d+(\.\d+)?\b", "N", msg)
    return msg[:160]


@dataclasses.dataclass
class Findings:
    """What a scan found in a log, counted as it reads each line."""

    levels: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    warnings: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    failures: list = dataclasses.field(default_factory=list)
    unprefixed: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    noise: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    secrets: collections.defaultdict = dataclasses.field(default_factory=lambda: collections.defaultdict(set))
    emails: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    pywarnings: collections.Counter = dataclasses.field(default_factory=collections.Counter)
    payload_lines: int = 0


def scan_message(findings: Findings, level: str, msg: str) -> None:
    """
    Count a log entry's level, its message's start, and its message when it is a warning or has no origin prefix.

    :param findings: The scan's findings so far.
    :param level: The entry's level, e.g. INFO.
    :param msg: The entry's message.
    """
    findings.levels[level] += 1
    findings.noise[template(msg).split(" ")[0]] += 1
    if level in ("WARNING", "ERROR", "CRITICAL"):
        findings.warnings[(level, template(msg))] += 1
    if not PREFIX.match(msg):
        findings.unprefixed[template(msg)] += 1


def scan_text(findings: Findings, number: int, line: str, is_entry: bool) -> None:
    """
    Look for failures, secrets, email addresses, LLM payloads and Python warnings anywhere in a line.

    :param findings: The scan's findings so far.
    :param number: The line's number, from 1.
    :param line: The line, without color codes.
    :param is_entry: True if the line starts a log entry, whose header a Python warning never has.
    """
    if FAILURE.search(line) and not NOT_FAILURE.search(line):
        findings.failures.append((number, line.strip()[:220]))
    for name, pattern in SECRETS.items():
        for found in pattern.finditer(line):
            findings.secrets[name].add(found.group(0)[:80])
    for found in EMAIL.findall(line):
        findings.emails[found] += 1
    if LLM_PAYLOAD.search(line):
        findings.payload_lines += 1
    warn = PYWARN.search(line)
    if warn and not is_entry:
        findings.pywarnings[f"{warn.group(1)}: {warn.group(2)[:140]}"] += 1


def scan(path: str) -> Findings:
    """
    Read a log file and count what it contains.

    :param path: The log file.
    :returns: The findings.
    """
    findings = Findings()
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, raw in enumerate(handle, 1):
            line = ANSI.sub("", raw.rstrip("\n"))
            match = HEADER.match(line)
            if match:
                scan_message(findings, match.group("level"), match.group("msg"))
            scan_text(findings, number, line, match is not None)
    return findings


def section(title: str) -> None:
    """Print a section's heading."""
    print(f"\n== {title} ==")


def report_problems(findings: Findings, top: int) -> None:
    """
    Print the levels, the failures, the warnings and the Python warnings.

    :param findings: The scan's findings.
    :param top: How many entries the longer sections list.
    """
    section("log levels")
    for level, count in findings.levels.most_common():
        print(f"{count:7d}  {level}")

    section("failure-looking lines (read each one)")
    for number, line in findings.failures[: top * 3]:
        print(f"{number:7d}: {line}")

    section("warnings and errors, by template (is each one a real problem?)")
    for (level, msg), count in findings.warnings.most_common():
        print(f"{count:5d}  {level:8s} {msg}")

    section("python warnings printed to stderr")
    for msg, count in findings.pywarnings.most_common():
        print(f"{count:5d}  {msg}")


def report_leaks(findings: Findings, top: int) -> None:
    """
    Print the possible secrets, the email addresses and the number of LLM payload lines.

    :param findings: The scan's findings.
    :param top: How many email addresses to list.
    """
    section("possible secrets and infrastructure identifiers")
    for name, values in findings.secrets.items():
        print(f"  {name}: {sorted(values)[:5]}")

    section("email addresses (PII?)")
    for address, count in findings.emails.most_common(top):
        print(f"{count:5d}  {address}")
    print(f"\n  lines that look like LLM prompt or response payloads: {findings.payload_lines}")


def report_style(findings: Findings, top: int) -> None:
    """
    Print the messages without an origin prefix, and the noisiest message starts.

    :param findings: The scan's findings.
    :param top: How many entries each section lists.
    """
    section("messages without an origin prefix (style defects)")
    for msg, count in findings.unprefixed.most_common(top):
        print(f"{count:5d}  {msg}")

    section("noisiest message starts (candidates for DEBUG)")
    total = sum(findings.noise.values()) or 1
    for start, count in findings.noise.most_common(top):
        print(f"{count:7d}  {100 * count / total:5.1f}%  {start[:120]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()

    findings = scan(args.path)
    report_problems(findings, args.top)
    report_leaks(findings, args.top)
    report_style(findings, args.top)
    return 0


if __name__ == "__main__":
    sys.exit(main())
