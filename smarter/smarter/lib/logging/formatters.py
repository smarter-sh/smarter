"""
Formatters that mask chat session keys in log messages.

A session key grants access to a chat, so it must not appear in the log. The formatters mask the complete output of a
record, including its traceback, so that a session key is masked regardless of which code logged it.
"""

# The standard library's logging, not smarter.lib.logging: this module is imported while the
# smarter.lib.logging package is still initializing, so importing the package here would be circular.
import logging
import re

SESSION_KEY_IN_TEXT_PATTERN = re.compile(r"[a-fA-F0-9]{64,}")
"""
A session key within a longer text: 64 consecutive hexadecimal digits.

Longer sequences match too, because a hexadecimal letter can precede the key without a separator.
"""

VISIBLE_CHARACTERS = 6
"""The number of characters at the end of a session key that stay visible, so that related records can be matched."""


def mask_session_keys(text: str) -> str:
    """
    Mask each session key in a text, except for its last characters.

    SHA-256 digests have the same format as session keys, and are masked too.

    .. code-block:: python

        mask_session_keys(f"GET /config/?session_key={session_key}")  # "GET /config/?session_key=****abcdef"

    :param text: The text, e.g. a formatted log record.
    :returns: The text with its session keys masked, as :func:`~smarter.common.utils.utils.mask_identifier` does.
    """

    def masked(match: re.Match[str]) -> str:
        """
        Return the masked session key.

        :param match: The match of a session key.
        :returns: Four asterisks, followed by the key's last characters.
        """
        session_key = match.group(0)
        return "****" + session_key[-VISIBLE_CHARACTERS:]

    return SESSION_KEY_IN_TEXT_PATTERN.sub(masked, text)


class SmarterFormatter(logging.Formatter):
    """
    A formatter that masks the chat session keys in each message and its traceback.

    The handlers in Django's ``LOGGING`` setting use it instead of :class:`logging.Formatter`, whose format strings it
    supports. Masking takes place after a record is formatted, so it doesn't depend on the code that logged the record.
    """

    def format(self, record: logging.LogRecord) -> str:
        """
        Format a log record.

        :param record: The log record, which isn't changed.
        :returns: The message and its traceback, if any, with session keys masked.
        """
        text = super().format(record)
        return mask_session_keys(text)


__all__ = ["SmarterFormatter", "mask_session_keys"]
