"""Test :mod:`smarter.lib.logging.formatters` and :mod:`smarter.lib.logging.access_formatter`."""

import logging
import sys
from logging.config import DictConfigurator
from typing import cast
from unittest import TestCase

from django.conf import settings

from smarter.common.utils import mask_identifier
from smarter.lib.logging.access_formatter import SmarterAccessFormatter
from smarter.lib.logging.formatters import SmarterFormatter, mask_session_keys
from smarter.lib.logging.streaming_file_handler import StreamingFileHandler
from smarter.lib.typing import SmarterDictType

SESSION_KEY = "0123456789abcdef" * 4
"""A made-up 64-character session key."""

MASKED = mask_identifier(SESSION_KEY)


class TestMaskSessionKeys(TestCase):
    """Session keys are masked wherever they occur in a text, and other text is unchanged."""

    def test_masks_every_key(self):
        """Each key is masked as mask_identifier() masks it, in upper and lower case."""
        text = f"https://example.com/config/?session_key={SESSION_KEY}&x=1 and {SESSION_KEY.upper()}"
        masked = mask_session_keys(text)
        self.assertEqual(
            masked, f"https://example.com/config/?session_key={MASKED}&x=1 and {mask_identifier(SESSION_KEY.upper())}"
        )

    def test_masks_a_key_without_a_separator(self):
        """A key that directly follows a hexadecimal letter, a color code or an underscore is masked."""
        for prefix in ("cache", "\033[1;31m", "session_"):
            with self.subTest(prefix=prefix):
                self.assertNotIn(SESSION_KEY, mask_session_keys(f"{prefix}{SESSION_KEY}\033[0m"))

    def test_keeps_shorter_hexadecimal_strings(self):
        """A UUID, a git commit id and an LLMClient's id aren't session keys."""
        text = "0f9a2f0e-9d0c-4f7b-8a55-0c1d2e3f4a5b bed32667e0a1b2c3d4e5f60718293a4b5c6d7e8f " + SESSION_KEY[:63]
        self.assertEqual(mask_session_keys(text), text)


class TestFormatters(TestCase):
    """The formatters mask the whole output, and settings.LOGGING uses them."""

    def record(self, **kwargs) -> logging.LogRecord:
        """Create a log record."""
        return logging.makeLogRecord({"name": "smarter.test", "levelname": "INFO", **kwargs})

    def test_masks_the_message(self):
        """A key in the arguments of a message is masked, and the record keeps its arguments."""
        record = self.record(msg="url: %s", args=(f"/config/?session_key={SESSION_KEY}",))
        self.assertEqual(SmarterFormatter("%(message)s").format(record), f"url: /config/?session_key={MASKED}")
        self.assertIn(SESSION_KEY, record.getMessage())

    def test_masks_the_traceback(self):
        """A key in the message of a logged exception is masked."""
        try:
            raise ValueError(f"no such chat: {SESSION_KEY}")
        except ValueError:
            record = self.record(msg="failed", exc_info=sys.exc_info())
        output = SmarterFormatter("%(message)s").format(record)
        self.assertNotIn(SESSION_KEY, output)
        self.assertIn(f"ValueError: no such chat: {MASKED}", output)

    def test_masks_the_access_log(self):
        """A key in the path of a request is masked."""
        args = ("127.0.0.1:1", "GET", f"/chats/{SESSION_KEY}/", "1.1", 200)
        record = self.record(name="uvicorn.access", msg='%s - "%s %s HTTP/%s" %d', args=args)
        formatter = SmarterAccessFormatter(fmt='"%(request_line)s" %(status_code)s', use_colors=False)
        output = formatter.format(record)
        self.assertNotIn(SESSION_KEY, output)
        self.assertIn(f"GET /chats/{MASKED}/ HTTP/1.1", output)

    def test_settings_logging_uses_them(self):
        """Every handler of settings.LOGGING has a formatter that masks session keys."""
        config = cast(SmarterDictType, settings.LOGGING)
        configurator = DictConfigurator(config)
        for name, handler in config["handlers"].items():
            with self.subTest(handler=name):
                formatter = configurator.configure_formatter(dict(config["formatters"][handler["formatter"]]))
                self.assertIsInstance(formatter, (SmarterFormatter, SmarterAccessFormatter))

    def test_the_streaming_file_handler_uses_them(self):
        """A job's log file is masked too."""
        handler = StreamingFileHandler(job_id="test-formatters")
        self.assertEqual(handler.format(self.record(msg=SESSION_KEY)), MASKED)
