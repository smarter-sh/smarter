"""
Capture the messages of Smarter's loggers, including the prefix with the caller's name.

:class:`~smarter.lib.logging.waffle_switched_logger.WaffleSwitchedLoggerWrapper` adds the prefix, so replacing the
logger of a module with a mock would omit it. :class:`WrappedLoggerCapture` replaces only the underlying logger, and
disables the condition of the wrapper, so that all messages are captured:

.. code-block:: python

    capture = WrappedLoggerCapture(self, receivers.logger)
    plugin_created.send(sender=self.__class__, plugin=plugin)
    self.assertIn("plugin_created()", capture.text())
"""

import logging
import unittest
from unittest import mock

from smarter.lib.logging import WaffleSwitchedLoggerWrapper


class WrappedLoggerCapture:
    """
    Capture the messages of one or more loggers for the duration of a test.

    :param test_case: The test case.
    :param loggers: The loggers, e.g. ``receivers.logger``.
    """

    def __init__(self, test_case: unittest.TestCase, *loggers: WaffleSwitchedLoggerWrapper):
        self.records: list[tuple[int, str]] = []
        self.mock = mock.MagicMock(spec=logging.Logger)
        self.mock.isEnabledFor.return_value = True
        self.mock.log.side_effect = self._record
        for logger in loggers:
            for attribute, value in (("_logger", self.mock), ("_condition_func", None)):
                patcher = mock.patch.object(logger, attribute, value)
                patcher.start()
                test_case.addCleanup(patcher.stop)

    def _record(self, level: int, msg, *args, **kwargs):  # pylint: disable=unused-argument
        """
        Format and store a message.

        It replaces the ``log()`` method of the loggers.

        :param level: The log level.
        :param msg: The message, with %-style placeholders for ``args``.
        """
        message = msg % args if args else msg
        self.records.append((level, message))

    def messages(self, level: "int | None" = None) -> list[str]:
        """
        Return the captured messages in chronological order.

        :param level: The log level of the messages, or None for all levels.
        :returns: The formatted messages.
        """
        selected = []
        for record_level, message in self.records:
            if level is None or record_level == level:
                selected.append(message)
        return selected

    def text(self, level: "int | None" = None) -> str:
        """
        Return the captured messages as one string.

        :param level: The log level of the messages, or None for all levels.
        :returns: The messages, one per line.
        """
        return "\n".join(self.messages(level))

    def count(self, level: "int | None" = None) -> int:
        """
        Return the number of captured messages.

        :param level: The log level of the messages, or None for all levels.
        :returns: The number of messages.
        """
        return len(self.messages(level))

    def clear(self) -> None:
        """Delete the captured messages."""
        self.records.clear()
