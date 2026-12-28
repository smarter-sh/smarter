"""Test utility functions."""

import base64
import os

from smarter.common.utils.utils import (
    bool_environment_variable,
    generate_fernet_encryption_key,
    hash_factory,
    is_async_context,
    mask_email,
    mask_identifier,
    mask_quoted_values,
    mask_string,
    mask_url_paths,
    mask_url_query,
)
from smarter.lib import logging
from smarter.lib.unittest.base_classes import SmarterTestBase

logger = logging.getSmarterLogger(__name__)


class TestUtils(SmarterTestBase):
    """Test utility functions."""

    def test_hash_factory_default_length(self):
        token = hash_factory()
        self.assertIsInstance(token, str)
        self.assertEqual(len(token), 16)
        # Should be hex
        int(token, 16)

    def test_hash_factory_custom_length(self):
        token = hash_factory(32)
        self.assertIsInstance(token, str)
        self.assertEqual(len(token), 32)
        int(token, 16)

    def test_is_async_context(self):
        # Should be False in normal sync test
        self.assertFalse(is_async_context())

    def test_bool_environment_variable_true(self):
        os.environ["TEST_BOOL"] = "true"
        self.assertTrue(bool_environment_variable("TEST_BOOL", False))
        os.environ["SMARTER_TEST_BOOL"] = "yes"
        del os.environ["TEST_BOOL"]
        self.assertTrue(bool_environment_variable("TEST_BOOL", False))
        del os.environ["SMARTER_TEST_BOOL"]

    def test_bool_environment_variable_false_and_default(self):
        os.environ["TEST_BOOL"] = "no"
        self.assertFalse(bool_environment_variable("TEST_BOOL", True))
        del os.environ["TEST_BOOL"]

        self.assertTrue(bool_environment_variable("MISSING_TEST_BOOL", True))
        self.assertFalse(bool_environment_variable("MISSING_TEST_BOOL", False))

        os.environ["ANOTHER_TEST_BOOL"] = "True"
        self.assertTrue(bool_environment_variable("ANOTHER_TEST_BOOL", False))
        os.environ["ANOTHER_TEST_BOOL"] = "true"
        self.assertTrue(bool_environment_variable("ANOTHER_TEST_BOOL", False))
        os.environ["ANOTHER_TEST_BOOL"] = "False"
        self.assertFalse(bool_environment_variable("ANOTHER_TEST_BOOL", True))
        os.environ["ANOTHER_TEST_BOOL"] = "false"
        self.assertFalse(bool_environment_variable("ANOTHER_TEST_BOOL", True))
        os.environ["ANOTHER_TEST_BOOL"] = "1"
        self.assertTrue(bool_environment_variable("ANOTHER_TEST_BOOL", False))

    def test_generate_fernet_encryption_key(self):
        key = generate_fernet_encryption_key()
        self.assertIsInstance(key, str)
        self.assertGreaterEqual(len(key), 32)
        # Should be urlsafe base64
        base64.urlsafe_b64decode(key.encode())

    def test_mask_email(self):
        self.assertEqual(mask_email("jane.doe@example.com"), "j****@example.com")
        self.assertEqual(mask_email("@example.com"), "****@example.com")
        self.assertEqual(mask_email("jane"), "j****")
        self.assertEqual(mask_email("jane@example.com", mask_char="#"), "j####@example.com")

    def test_mask_email_empty(self):
        self.assertEqual(mask_email(""), "")
        self.assertEqual(mask_email(None), "")

    def test_mask_identifier(self):
        key = "77846410f51045319bd666642e325c05"
        self.assertEqual(mask_identifier(key), "****325c05")
        self.assertEqual(mask_identifier(key, visible=4), "****5c05")
        self.assertEqual(mask_identifier(key, mask_char="#"), "####325c05")
        self.assertEqual(mask_identifier("short"), "****")
        self.assertEqual(mask_identifier(""), "")
        self.assertEqual(mask_identifier(None), "")

    def test_mask_url_query(self):
        """A session_key in the query is masked, and the rest of the url is kept (issue #1000)."""
        key = "0123456789abcdef" * 4
        url = f"https://example.com/api/v1/llm-clients/abc/config/?session_key={key}"
        masked = mask_url_query(url)
        self.assertEqual(masked, "https://example.com/api/v1/llm-clients/abc/config/?session_key=****abcdef")
        self.assertNotIn(key, masked)

        url = f"https://example.com/api/web/console/logs/stream/?level=DEBUG&session_key={key}"
        masked = mask_url_query(url)
        self.assertEqual(masked, "https://example.com/api/web/console/logs/stream/?level=DEBUG&session_key=****abcdef")

    def test_mask_url_query_without_a_sensitive_parameter(self):
        """A url without a query, or without a sensitive parameter, is unchanged."""
        self.assertEqual(mask_url_query("https://example.com/config/"), "https://example.com/config/")
        self.assertEqual(mask_url_query("https://example.com/?level=DEBUG"), "https://example.com/?level=DEBUG")
        self.assertEqual(mask_url_query(""), "")
        self.assertEqual(mask_url_query(None), "")

    def test_mask_url_query_keeps_other_queries_exactly(self):
        """A query without a sensitive parameter keeps its encoding, e.g. %20 doesn't become +."""
        path = "/api/v1/search/?q=hello%20world&tag=a%2Fb"
        self.assertEqual(mask_url_query(path), path)

    def test_mask_url_query_of_a_path(self):
        """A path with a query string, as the uvicorn access log has it, is masked too."""
        key = "0123456789abcdef" * 4
        masked = mask_url_query(f"/api/v1/llm-clients/abc/config/?session_key={key}")
        self.assertEqual(masked, "/api/v1/llm-clients/abc/config/?session_key=****abcdef")

    def test_mask_url_paths(self):
        """Each url keeps its scheme and host, and the rest of the text is unchanged."""
        error = "https://example.com/jane?token=abc redirected to http://user:pw@example.org:8080?q=jane twice"
        self.assertEqual(
            mask_url_paths(error), "https://example.com/... redirected to http://example.org:8080/... twice"
        )
        self.assertEqual(mask_url_paths("https://example.com"), "https://example.com")
        self.assertEqual(mask_url_paths("HTTP 404"), "HTTP 404")
        self.assertEqual(mask_url_paths(None), "None")

    def test_mask_quoted_values(self):
        """What a database's error quotes is removed, even when a value holds a quote itself."""
        self.assertEqual(mask_quoted_values("Duplicate entry 'O'Brien' for key 'name'"), "Duplicate entry '...'")
        self.assertEqual(mask_quoted_values("The server has gone away"), "The server has gone away")

    def test_mask_string_basic(self):
        string_length = 12
        masked = mask_string("supersecretpassword", mask_char="*", mask_length=4, string_length=string_length)
        self.assertTrue(masked.endswith("word"))
        self.assertEqual(len(masked), min(len("supersecretpassword"), string_length))

    def test_mask_string_truncate(self):
        masked = mask_string("supersecretpassword", mask_char="#", mask_length=3, string_length=8)
        self.assertEqual(masked, "#####ord")

    def test_mask_string_short(self):
        """A string of which the last characters would be all or most is masked entirely, and so is its length."""
        for short in ("a", "abc", "abcd", "abcde", "abcdefg"):
            with self.subTest(short=short):
                self.assertEqual(mask_string(short, mask_length=4), "*" * 12)
        self.assertEqual(mask_string("abcdefgh", mask_length=4), "****efgh")

    def test_mask_string_empty(self):
        self.assertEqual(mask_string(""), "")

    def test_mask_string_shows_nothing(self):
        """A mask_length of 0 leaves no character visible."""
        self.assertEqual(mask_string("secret", mask_length=0), "******")

    def test_mask_string_bytes(self):
        masked = mask_string(b"secret", mask_length=2)
        self.assertTrue(masked.endswith("et"))
