"""
The message of a journaled response: what a person reads about how a request ended.

A response journaled by :class:`~smarter.lib.journal.http.SmarterJournaledJsonResponse` has a ``message``, e.g.
``LLMClient stackademy_sql applied successfully``, and an error response the ``description`` of its ``error``. The
dashboard's Recent Activity and the cli's history show it, shortened.
"""

from typing import Optional

from smarter.lib.journal.enum import (
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
)

MAX_MESSAGE_LENGTH = 200
"""The longest message of an entry, in characters.

A longer one is truncated.
"""


def journal_message(response: object) -> Optional[str]:
    """
    The message of a journaled response, or the description of its error.

    :param response: The journaled response's JSON.
    :returns: The message, truncated to :data:`MAX_MESSAGE_LENGTH`, or None if it has none.
    """
    if not isinstance(response, dict):
        return None
    message = response.get(SmarterJournalApiResponseKeys.MESSAGE)
    error = response.get(SmarterJournalApiResponseKeys.ERROR)
    if not message and isinstance(error, dict):
        message = error.get(SmarterJournalApiResponseErrorKeys.DESCRIPTION)
    if not isinstance(message, str):
        return None
    retval = message[:MAX_MESSAGE_LENGTH]
    return retval


__all__ = ["MAX_MESSAGE_LENGTH", "journal_message"]
