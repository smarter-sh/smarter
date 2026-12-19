#!/usr/bin/env python3
"""Report which commit messages in a pull request pass commitlint, and which ones fail.

Background
----------

commitlint is an open source command-line tool that checks whether a git commit message follows the
Conventional Commits format, ``type(scope): description``, e.g. ``fix(secret): mask the value in the
log``. Smarter relies on that format: when a release is made, semantic-release reads the commit messages
to choose the next version number and to write the change log. A message that it can't parse, e.g.
``fixed stuff``, is left out of both.

The Commitlint workflow, ``.github/workflows/commitlint.yml``, runs commitlint on GitHub each time
somebody opens a pull request or pushes a commit to one. When a message breaks the rules, the pull
request's check fails, and an AI suggests a better message. The rules are in ``commitlint.config.js``.

What this script does
---------------------

This script is the workflow's last step. It runs after every check, pass or fail. It runs commitlint on
each commit of the pull request, one at a time, and reports the results in two places:

- the run's Summary page, which is the first page that GitHub shows when you open a run of the workflow,
  gets a table with one row per commit, then how many passed and failed;
- the pull request's Checks tab gets an error annotation for each commit that failed.

``ai_review.py`` uses this module's functions that run git and commitlint.

Usage
-----

The workflow runs it from the repository's root, after installing commitlint::

    python3 -I scripts/.github/workflows/commitlint/summary.py

It reads these environment variables, which the workflow sets:

- ``FIRST``: the commit that the pull request starts from, which is left out of the report;
- ``LAST``: the pull request's newest commit;
- ``LINT_RESULT``: the outcome of the workflow's check, ``success`` or ``failure``;
- ``GITHUB_STEP_SUMMARY``: the file that GitHub shows on the Summary page.

Credits
-------

Built by students of the University of British Columbia course DAP20, AI Workflow Automation 2, in
December 2026, as their capstone project. Their pull requests, and the functions here that carry on
their work:

- https://github.com/smarter-sh/smarter/pull/1250:
  the table of commits, and the annotations: ``summary`` and ``annotation``;
- https://github.com/smarter-sh/smarter/pull/1262:
  the verdict and the statistics: ``summary``.
"""

import os
import subprocess  # nosec B404: runs git and commitlint with fixed argument lists, and no shell
import sys
from dataclasses import dataclass

COMMITLINT = "node_modules/.bin/commitlint"


@dataclass
class Commit:
    """A commit of the pull request, and whether its message passes commitlint."""

    short_sha: str
    subject: str
    passed: bool


def git(*arguments: str) -> str:
    """
    Run git, and return what it prints.

    :param arguments: Git's arguments, e.g. ``"rev-list", "main..alpha"``.
    :returns: Its standard output, without the surrounding whitespace.
    :raises subprocess.CalledProcessError: If git fails.
    """
    result = subprocess.run(  # nosec B603 B607
        ["git", *arguments], check=True, capture_output=True, text=True, errors="replace"
    )
    return result.stdout.strip()


def commitlint_errors(message: str) -> str:
    """
    What commitlint says is wrong with a commit message, by the rules of commitlint.config.js.

    :param message: The whole message.
    :returns: Commitlint's output, or an empty string when it accepts the message.
    """
    result = subprocess.run([COMMITLINT], input=message, capture_output=True, text=True, check=False)  # nosec B603
    if result.returncode == 0:
        return ""
    output = result.stdout.strip() or result.stderr.strip()
    return output or "commitlint rejected the message"


def passes_commitlint(message: str) -> bool:
    """
    Whether a commit message passes the rules of commitlint.config.js.

    :param message: The whole message.
    :returns: True when commitlint accepts it.
    """
    return commitlint_errors(message) == ""


def read_commits(first: str, last: str) -> list[Commit]:
    """
    Read the pull request's commits, and check each one's message.

    :param first: The commit that the pull request starts from, which is left out.
    :param last: The pull request's newest commit.
    :returns: The commits, oldest first.
    """
    commits = []
    shas = git("rev-list", "--reverse", f"{first}..{last}").split()
    for sha in shas:
        short_sha = git("rev-parse", "--short", sha)
        subject = git("log", "-1", "--format=%s", sha)
        message = git("log", "-1", "--format=%B", sha)
        passed = passes_commitlint(message)
        commit = Commit(short_sha=short_sha, subject=subject, passed=passed)
        commits.append(commit)
    return commits


def annotation(commit: Commit) -> str:
    """
    The GitHub Actions command that marks a failed commit on the pull request's Checks tab.

    Anyone can write a commit message, so its special characters are escaped. That keeps the message
    from starting a command of its own.

    :param commit: The failed commit.
    :returns: The command, which takes effect when it is printed.
    """
    subject = commit.subject.replace("%", "%25")
    subject = subject.replace("\r", "%0D")
    subject = subject.replace("\n", "%0A")
    return f"::error title=Commit {commit.short_sha} is not a Conventional Commit::{subject}"


def summary(commits: list[Commit], lint_passed: bool) -> str:
    """
    The report on the run's Summary page.

    :param commits: The pull request's commits.
    :param lint_passed: The workflow's own commitlint step passed.
    :returns: The report, in Markdown.
    """
    verdict = "Validation failed. Author review and correction required."
    if lint_passed:
        verdict = "All commit messages passed validation."
    lines = [
        "",
        "## Commitlint Quality Report",
        "",
        verdict,
        "",
        "| Result | Commit | First line |",
        "| --- | --- | --- |",
    ]
    passed_count = 0
    for commit in commits:
        result = "❌ failed"
        if commit.passed:
            result = "✅ passed"
            passed_count += 1
        subject = commit.subject.replace("|", "\\|")
        lines.append(f"| {result} | {commit.short_sha} | {subject} |")

    total = len(commits)
    rate = "N/A"
    if total > 0:
        percentage = passed_count * 100 // total
        rate = f"{percentage}%"
    lines += [
        "",
        "### Validation Statistics",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Commits Reviewed | {total} |",
        f"| Passed | {passed_count} |",
        f"| Failed | {total - passed_count} |",
        f"| Compliance Rate | {rate} |",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    """
    Print the annotations, and write the summary.

    :returns: The exit code.
    """
    commits = read_commits(os.environ["FIRST"], os.environ["LAST"])
    for commit in commits:
        if not commit.passed:
            print(annotation(commit))

    lint_passed = os.environ["LINT_RESULT"] == "success"
    report = summary(commits, lint_passed)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary_file:
        summary_file.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
