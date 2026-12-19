"""
Tests of scripts/.github/workflows/commitlint/summary.py, the Commitlint workflow's report on each commit.

They need only the standard library and git. Run them from the repository's root:

    python -m unittest discover -s scripts/tests -t scripts
"""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / ".github" / "workflows" / "commitlint"))

import summary as commitlint_summary  # noqa: E402  pylint: disable=wrong-import-position


def fake_commitlint(message):
    """Stand in for commitlint: a message passes when it starts with docs."""
    return message.startswith("docs")


class TestCommitlintSummary(unittest.TestCase):
    """Runs the script's main() against a real, temporary git repository."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git("init", "--quiet")
        self.first = self.commit("chore: start")

    def git(self, *arguments):
        """Run git in the temporary repository, without the developer's own configuration."""
        settings = ["user.name=Test", "user.email=test@example.com", "commit.gpgsign=false", "core.hooksPath=/dev/null"]
        options = []
        for setting in settings:
            options += ["-c", setting]
        result = subprocess.run(["git", *options, *arguments], check=True, capture_output=True, text=True)
        return result.stdout.strip()

    def commit(self, message):
        """Make a commit, and return its short id."""
        self.git("commit", "--quiet", "--allow-empty", "--message", message)
        return self.git("rev-parse", "--short", "HEAD")

    def run_main(self, lint_result):
        """Run main(), and return what it printed and the summary it wrote."""
        environment = {
            "PATH": os.environ["PATH"],
            "FIRST": self.first,
            "LAST": self.git("rev-parse", "HEAD"),
            "LINT_RESULT": lint_result,
            "GITHUB_STEP_SUMMARY": "summary.md",
        }
        output = io.StringIO()
        with (
            mock.patch.object(commitlint_summary, "passes_commitlint", fake_commitlint),
            mock.patch.dict("os.environ", environment, clear=True),
            redirect_stdout(output),
        ):
            self.assertEqual(commitlint_summary.main(), 0)
        return output.getvalue(), Path("summary.md").read_text(encoding="utf-8")

    def test_a_failed_commit_is_annotated_and_counted(self):
        good = self.commit("docs: explain the setup")
        bad = self.commit("::warning::100% | bad")
        output, summary = self.run_main("failure")

        self.assertEqual(output, f"::error title=Commit {bad} is not a Conventional Commit::::warning::100%25 | bad\n")
        self.assertIn("Validation failed.", summary)
        self.assertIn(
            f"| ✅ passed | {good} | docs: explain the setup |\n| ❌ failed | {bad} | ::warning::100% \\| bad |",
            summary,
        )
        self.assertIn("| Commits Reviewed | 2 |\n| Passed | 1 |\n| Failed | 1 |\n| Compliance Rate | 50% |", summary)

    def test_all_passed(self):
        self.commit("docs: explain the setup")
        output, summary = self.run_main("success")
        self.assertEqual(output, "")
        self.assertIn("All commit messages passed validation.", summary)
        self.assertIn("| Compliance Rate | 100% |", summary)

    def test_no_commits(self):
        _, summary = self.run_main("success")
        self.assertIn("| Compliance Rate | N/A |", summary)

    def test_passes_commitlint_reads_the_exit_code(self):
        for program, expected in (("true", True), ("false", False)):
            with mock.patch.object(commitlint_summary, "COMMITLINT", program):
                self.assertEqual(commitlint_summary.passes_commitlint("docs: text"), expected)


if __name__ == "__main__":
    unittest.main()
