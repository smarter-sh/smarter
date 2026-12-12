"""Test smarter.lib.logging.startup: the logging that a process has before Django configures it."""

import io
import logging
from typing import cast
from unittest import TestCase
from unittest.mock import patch

from smarter.lib.logging.startup import (
    LOG_DATE_FORMAT,
    LOG_FORMAT,
    QUIET_LOGGERS,
    STARTUP_LOG_LEVEL,
    configure_startup_logging,
)
from smarter.lib.typing import SmarterDictType


class TestConfigureStartupLogging(TestCase):
    """The root logger gets Smarter's format before Django's LOGGING, and is left alone after it."""

    def setUp(self):
        root = logging.getLogger()
        self.saved_handlers = list(root.handlers)
        self.saved_level = root.level
        self.saved_quiet_levels = {name: logging.getLogger(name).level for name in QUIET_LOGGERS}

    def tearDown(self):
        root = logging.getLogger()
        root.handlers = self.saved_handlers
        root.setLevel(self.saved_level)
        for name, level in self.saved_quiet_levels.items():
            logging.getLogger(name).setLevel(level)

    def test_an_unconfigured_root_gets_the_format(self):
        """Before Django, an INFO record is logged with its timestamp and level, as LOGGING formats it."""
        root = logging.getLogger()
        root.handlers = []
        stream = io.StringIO()
        with patch("smarter.lib.logging.startup.sys.stderr", stream):
            self.assertTrue(configure_startup_logging())
        self.assertEqual(root.level, STARTUP_LOG_LEVEL)
        logging.getLogger("smarter.test").info("hello")
        line = stream.getvalue()
        self.assertRegex(line, r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] INFO hello\n$")
        # a third-party library's INFO, e.g. botocore's "Found credentials ...", stays out, as in LOGGING.
        logging.getLogger("botocore.credentials").info("Found credentials in shared credentials file")
        self.assertNotIn("Found credentials", stream.getvalue())

    def test_a_configured_root_is_left_alone(self):
        """Once a handler is in place, e.g. Django's, nothing changes."""
        root = logging.getLogger()
        handler = logging.NullHandler()
        root.handlers = [handler]
        self.assertFalse(configure_startup_logging())
        self.assertEqual(root.handlers, [handler])

    def test_it_is_the_format_of_logging(self):
        """Django's LOGGING uses the same format, so the first lines look like the rest."""
        # pylint: disable=import-outside-toplevel
        from django.conf import settings

        logging_settings = cast(SmarterDictType, settings.LOGGING)
        standard = logging_settings["formatters"]["standard"]
        self.assertEqual(standard["format"], LOG_FORMAT)
        self.assertEqual(standard["datefmt"], LOG_DATE_FORMAT)
