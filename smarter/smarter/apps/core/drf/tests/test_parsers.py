"""Test the parser of YAML requests, :mod:`smarter.apps.core.platform.api.parsers`."""

from io import BytesIO
from unittest.mock import patch

from rest_framework.exceptions import ParseError

from smarter.apps.core.platform.api.parsers import YAMLParser
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestYAMLParser(SmarterTestBase):
    """
    Test that YAMLParser returns the parsed document, and reports invalid YAML as the client's error.

    The API accepts manifests in YAML. A mistake in one is the client's to correct, so any parsing failure must be
    raised as a ParseError, which Django REST Framework answers with a 400. The message must not include the YAML
    library's own, which describes the parser's internals. The parser is given streams directly, without a request.
    """

    def setUp(self):
        super().setUp()
        self.parser = YAMLParser()

    def test_parse_valid_yaml(self):
        yaml_data = b"foo: bar\nbaz: 123"
        stream = BytesIO(yaml_data)
        result = self.parser.parse(stream)
        self.assertEqual(result, {"foo": "bar", "baz": 123})

    def test_parse_invalid_yaml(self):
        """Invalid YAML is a ParseError, whose message leaves out the YAML library's details."""
        yaml_data = b"foo: [unclosed"
        stream = BytesIO(yaml_data)
        with self.assertRaises(ParseError) as ctx:
            self.parser.parse(stream)
        self.assertIn("YAML parse error", str(ctx.exception))
        # the parser's own message, which describes its internals, is not returned to the client.
        self.assertNotIn("unclosed", str(ctx.exception))
        self.assertNotIn("line", str(ctx.exception))

    def test_the_log_does_not_quote_the_body(self):
        """The body may be a Secret's manifest, so neither its line nor a word of it is logged."""
        for value in ("*hunter2", "!hunter2 x", "[hunter2", "'hunter2"):
            with self.subTest(value=value), patch("smarter.apps.core.platform.api.parsers.logger") as mock_logger:
                body = f"spec:\n  config:\n    value: {value}\n".encode()
                with self.assertRaises(ParseError):
                    self.parser.parse(BytesIO(body))
                logged = str(mock_logger.method_calls)
                self.assertIn("line ", logged)
                self.assertNotIn("hunter2", logged)

    def test_parse_value_error(self):
        # Simulate a ValueError by patching stream.read to raise ValueError
        class BadStream:
            """
            Stand in for a request body that can't be read.

            :meth:`read` raises a ValueError, which the parser must turn into a ParseError.
            """

            def read(self):
                raise ValueError("bad stream")

        with self.assertRaises(ParseError) as ctx:
            self.parser.parse(BadStream())
        self.assertIn("YAML parse error", str(ctx.exception))
