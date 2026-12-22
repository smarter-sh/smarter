"""Test :mod:`smarter.apps.backoffice.llmtool.end_user`, which tells the LLM's tools who the chat's signed-in user is."""

from smarter.apps.backoffice.llmtool.end_user import (
    EndUser,
    current_end_user,
    current_end_user_key,
    end_user_context,
    header_value,
    mentions_user_id,
    path_segment,
    redact_user_id,
    with_user_id,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

ADA = EndUser(user_id="ada", key="a" * 64)


class TestEndUser(SmarterTestBase):
    """Test the current user, and the places that their id goes."""

    def test_end_user_context(self):
        """The user is known inside the block, also when it raises, and nested blocks restore the outer user."""
        self.assertIsNone(current_end_user())
        self.assertEqual(current_end_user_key(), "")
        with end_user_context(ADA):
            self.assertEqual(current_end_user(), ADA)
            self.assertEqual(current_end_user_key(), ADA.key)
            with end_user_context(None):
                self.assertIsNone(current_end_user())
            self.assertEqual(current_end_user(), ADA)
        with self.assertRaises(ValueError):
            with end_user_context(ADA):
                raise ValueError("boom")
        self.assertIsNone(current_end_user())
        self.assertNotIn("'ada'", repr(ADA))

    def test_mentions_user_id(self):
        """The placeholder is found in strings, lists and dicts, at any depth."""
        for value in ("{smarter_user_id}", "id={smarter_user_id}", ["x", {"a": ["{smarter_user_id}"]}]):
            with self.subTest(value=value):
                self.assertTrue(mentions_user_id(value))
        others: list[object] = ["smarter_user_id", "{user_id}", None, 1, [], {"{smarter_user_id}": "a key"}]
        for other in others:
            with self.subTest(other=other):
                self.assertFalse(mentions_user_id(other))

    def test_with_user_id(self):
        """The placeholder is replaced at any depth, in a copy, and other values are kept."""
        body = {"student": ["{smarter_user_id}", 1, None], "term": "fall"}
        self.assertEqual(with_user_id(body, "ada"), {"student": ["ada", 1, None], "term": "fall"})
        self.assertEqual(body["student"][0], "{smarter_user_id}")
        self.assertEqual(with_user_id("{smarter_user_id}", "a b", encode=header_value), "a%20b")

    def test_header_value(self):
        """Visible ASCII is sent as it is, and nothing can end the header."""
        for user_id, expected in {
            "auth0|5f7c@example.com": "auth0|5f7c@example.com",
            "a b": "a%20b",
            "50%": "50%25",
            "a\r\nX: 1": "a%0D%0AX:%201",
            "Zoë": "Zo%C3%AB",
        }.items():
            with self.subTest(user_id=user_id):
                self.assertEqual(header_value(user_id), expected)

    def test_path_segment(self):
        """An id is one segment of a path, and can't name another."""
        self.assertEqual(path_segment("a/../b?c#d"), "a%2F..%2Fb%3Fc%23d")
        for user_id in (".", ".."):
            with self.subTest(user_id=user_id), self.assertRaises(ValueError):
                path_segment(user_id)

    def test_redact_user_id(self):
        """The id is removed from a message in each form it takes, when it stands alone."""
        self.assertEqual(redact_user_id("no user, no change: ada"), "no user, no change: ada")
        cases = [
            ("ada", "student ada, not adamant", "student {smarter_user_id}, not adamant"),
            ("1", "HTTP 401 for /students/1/", "HTTP 401 for /students/{smarter_user_id}/"),
            ("a/b", "GET /students/a%2Fb", "GET /students/{smarter_user_id}"),
            ("o'neil", "id = 'o''neil'", "id = '{smarter_user_id}'"),
            ("a\\b", "id = 'a\\\\b'", "id = '{smarter_user_id}'"),
        ]
        for user_id, text, expected in cases:
            with self.subTest(user_id=user_id), end_user_context(EndUser(user_id=user_id, key="k")):
                self.assertEqual(redact_user_id(text), expected)
