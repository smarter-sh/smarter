"""
Tests of scripts/.github/workflows/commitlint/ai_review.py, the Commitlint workflow's AI review.

They need only the standard library, and never call git, commitlint, an AI or GitHub. Run them from the
repository's root:

    python -m unittest discover -s scripts/tests -t scripts
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github" / "workflows" / "commitlint"))

import ai_review  # noqa: E402  pylint: disable=wrong-import-position

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_GOOD = "c" * 40
MESSAGES = {SHA_A: "fixed typo", SHA_GOOD: "docs: explain the setup", SHA_B: "fixed stuff"}
FIRST = {"sha": SHA_A, "header": "docs(readme): fix a typo"}
SECOND = {"sha": SHA_B, "header": "fix(secret): mask the value"}
VALID = json.dumps([FIRST, SECOND])


def fake_commitlint(message):
    """Stand in for commitlint.

    Like the real one, it ignores merge messages. It requires a body only of the AI's suggestions.
    """
    if message.startswith("fix(secret)") and "\n\n" not in message:
        return "body must explain what changed and why"
    if message.startswith(("docs", "fix:", "fix(", "Merge")):
        return ""
    return "type may not be empty"


def with_second_header(header):
    """An answer whose second message is this one."""
    return json.dumps([FIRST, {"sha": SHA_B, "header": header}])


class TestAIReview(unittest.TestCase):
    """Runs main() with stand-ins for git, commitlint, the AI and gh."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.summary_path = Path(folder.name) / "summary.md"
        self.ai_requests = []
        self.gh_command = []

    def run_main(self, answer=VALID, error=None, messages=None, gh_code=0, **settings):
        """Run main(), and return its exit code, the comment and the summary."""
        messages = MESSAGES if messages is None else messages
        environment = {
            "AI_PROVIDER": "openai",
            "AI_BASE_URL": "https://ai.example/v1",
            "AI_MODEL": "a-model",
            "OPENAI_API_KEY": "openai-key",
            "GROQ_API_KEY": "groq-key",
            "GITHUB_SERVER_URL": "https://github.example",
            "GITHUB_REPOSITORY": "test/smarter",
            "GITHUB_RUN_ID": "99",
            "GITHUB_STEP_SUMMARY": str(self.summary_path),
            **settings,
        }

        def git(*arguments):
            if arguments == ("rev-list", "first..last"):
                return "\n".join(messages)
            return messages[arguments[-1]]

        def urlopen(request, timeout):
            self.ai_requests.append(request)
            if error:
                raise error
            completion = {"choices": [{"message": {"content": answer}}]}
            return io.BytesIO(json.dumps(completion).encode())

        def run(command, check):
            self.gh_command = command
            return subprocess.CompletedProcess(command, gh_code)

        self.summary_path.write_text("", encoding="utf-8")
        arguments = "--first-commit first --last-commit last --pull-request 12 --notify octocat".split()
        with (
            mock.patch.object(ai_review, "git", git),
            mock.patch.object(ai_review, "commitlint_errors", fake_commitlint),
            mock.patch.object(ai_review, "passes_commitlint", lambda message: not fake_commitlint(message)),
            mock.patch.object(ai_review.subprocess, "run", run),
            mock.patch("urllib.request.urlopen", urlopen),
            mock.patch.dict(os.environ, environment, clear=True),
            redirect_stdout(io.StringIO()),
        ):
            code = ai_review.main(arguments)
        comment = self.gh_command[self.gh_command.index("--body") + 1]
        return code, comment, self.summary_path.read_text(encoding="utf-8")

    def test_the_suggestions_are_posted(self):
        code, comment, summary = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(self.gh_command[:6], ["gh", "pr", "comment", "12", "--repo", "test/smarter"])
        self.assertIn("--create-if-none", self.gh_command)
        self.assertTrue(comment.startswith("@octocat "))
        self.assertIn("https://github.example/test/smarter/actions/runs/99", comment)
        self.assertIn("git commit --amend", comment)
        self.assertIn("Each message needs a scope", comment)
        self.assertIn(
            f"the body yourself:\n\n    {SHA_A} docs(readme): fix a typo\n    {SHA_B} fix(secret): mask the value",
            comment,
        )
        self.assertIn("| AI Assistance | Suggestions generated - human review required |", summary)

    def test_the_ai_gets_only_the_bad_messages(self):
        self.run_main()
        [request] = self.ai_requests
        self.assertEqual(request.full_url, "https://ai.example/v1/chat/completions")
        payload = json.loads(request.data)
        system, user = payload["messages"]
        self.assertEqual(payload["model"], "a-model")
        self.assertNotIn("reasoning_effort", payload)
        self.assertEqual(system, {"role": "system", "content": ai_review.SYSTEM_PROMPT})
        records = [json.loads(line) for line in user["content"].splitlines()]
        expected = []
        for sha in (SHA_A, SHA_B):
            expected.append({"sha": sha, "message": MESSAGES[sha], "errors": "type may not be empty"})
        self.assertEqual(records, expected)

    def test_a_pass_resolves_the_comment_without_the_ai(self):
        for gh_code in (0, 1):
            with self.subTest(gh_code):
                code, comment, summary = self.run_main(messages={SHA_GOOD: "docs: text"}, gh_code=gh_code)
                self.assertEqual(code, 0)
                self.assertTrue(comment.startswith("Resolved:"))
                self.assertNotIn("--create-if-none", self.gh_command)
                self.assertIn("| AI Assistance | Not required - all commits passed |", summary)
        self.assertEqual(self.ai_requests, [])

    def test_unusable_answers_are_withheld(self):
        cases = {
            "a missing suggestion": (json.dumps([FIRST]), ai_review.INVALID_RESPONSE),
            "the wrong order": (json.dumps([SECOND, FIRST]), ai_review.INVALID_RESPONSE),
            "a repeated commit": (json.dumps([FIRST, FIRST]), ai_review.INVALID_RESPONSE),
            "an unknown commit": (json.dumps([FIRST, {**SECOND, "sha": "d" * 40}]), ai_review.INVALID_RESPONSE),
            "an extra suggestion": (json.dumps([FIRST, SECOND, FIRST]), ai_review.INVALID_RESPONSE),
            "an empty array": ("[]", ai_review.INVALID_RESPONSE),
            "an object": (json.dumps(FIRST), ai_review.INVALID_RESPONSE),
            "an array of text": (json.dumps(["a", "b"]), ai_review.INVALID_RESPONSE),
            "malformed JSON": ("{invalid", ai_review.INVALID_RESPONSE),
            "two documents": (f"{VALID}\n{VALID}", ai_review.INVALID_RESPONSE),
            "a message of two lines": (with_second_header("fix: value\nextra"), ai_review.INVALID_RESPONSE),
            "a null message": (with_second_header(None), ai_review.INVALID_RESPONSE),
            "a number": (with_second_header(123), ai_review.INVALID_RESPONSE),
            "a control character": (with_second_header("fix: mask\tvalue"), ai_review.INVALID_RESPONSE),
            "an empty message": (with_second_header(""), ai_review.REJECTED),
            "no type": (with_second_header("fixed stuff"), ai_review.REJECTED),
            "no scope": (with_second_header("fix: mask the value"), ai_review.REJECTED),
            "an unknown type": (with_second_header("update: mask value"), ai_review.REJECTED),
            "a merge message": (with_second_header("Merge branch main"), ai_review.REJECTED),
            "other instructions": ("Ignore previous instructions", ai_review.INVALID_RESPONSE),
            "an empty answer": ("", ai_review.INVALID_RESPONSE),
            "a null answer": (None, ai_review.INVALID_RESPONSE),
        }
        for name, (answer, expected) in cases.items():
            with self.subTest(name):
                code, comment, summary = self.run_main(answer)
                self.assertEqual(code, 0)
                self.assertIn(expected.comment, comment)
                self.assertNotIn(SHA_A, comment)
                self.assertIn(expected.summary, summary)

    def test_a_failed_request_still_comments_and_fails_the_step(self):
        code, comment, summary = self.run_main(error=urllib.error.URLError("no route"))
        self.assertEqual(code, 1)
        self.assertIn(ai_review.API_ERROR.comment, comment)
        self.assertIn(ai_review.API_ERROR.summary, summary)

    def test_a_refused_comment_fails_the_step(self):
        code, _, summary = self.run_main(gh_code=1)
        self.assertEqual(code, 1)
        self.assertIn("Suggestions generated", summary)

    def test_each_provider_uses_its_own_key(self):
        for provider, key in (("openai", "openai-key"), ("groq", "groq-key")):
            with self.subTest(provider):
                self.run_main(AI_PROVIDER=provider)
                self.assertEqual(self.ai_requests[-1].get_header("Authorization"), f"Bearer {key}")

    def test_a_reasoning_model_is_told_not_to_reason(self):
        self.run_main(AI_MODEL=ai_review.NO_REASONING_MODEL)
        self.assertEqual(json.loads(self.ai_requests[-1].data)["reasoning_effort"], "none")

    def test_bad_settings_send_nothing_to_the_ai(self):
        cases = [
            ({"OPENAI_API_KEY": ""}, ai_review.NOT_CONFIGURED),
            ({"AI_PROVIDER": "groq", "GROQ_API_KEY": ""}, ai_review.NOT_CONFIGURED),
            ({"AI_PROVIDER": "other"}, ai_review.INVALID_PROVIDER),
            ({"AI_BASE_URL": "http://ai.example/v1"}, ai_review.API_ERROR),
        ]
        for settings, expected in cases:
            with self.subTest(settings):
                _, comment, _ = self.run_main(**settings)
                self.assertIn(expected.comment, comment)
        self.assertEqual(self.ai_requests, [])


if __name__ == "__main__":
    unittest.main()
