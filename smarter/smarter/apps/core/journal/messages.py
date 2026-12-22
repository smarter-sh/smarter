"""
The message of a journaled response: what a person reads about how a request ended.

A response journaled by :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse` has a ``message``, e.g.
``LLMClient stackademy_sql applied successfully``, and an error response the ``description`` of its ``error``. The
dashboard's Recent Activity and the cli's history show it, shortened.

A request that failed may have its reason elsewhere: a Proxy's response is the provider's own, and every provider
writes its errors in its own way. :func:`journal_failure` reads both, for the report of errors.
"""

from dataclasses import dataclass
from typing import Optional

from pydantic import JsonValue

from smarter.apps.core.journal.enum import (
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


@dataclass
class JournalFailure:
    """Why a journaled request failed.

    It never has the response's stack trace.
    """

    error_class: str
    message: str


ERROR_CLASS_KEYS = ("errorClass", "type", "code", "status", "title")
"""Where an error says what it is, the most exact first: Smarter's, then the LLM providers'."""

ERROR_MESSAGE_KEYS = ("description", "message", "detail")
"""Where an error says why, Smarter's first, then the LLM providers'."""


def first_text(error: dict[str, JsonValue], keys: tuple[str, ...]) -> str:
    """
    The first of some keys' values that is text.

    :param error: The error.
    :param keys: The keys, in order.
    :returns: The text, truncated to :data:`MAX_MESSAGE_LENGTH`, or an empty string if there is none.
    """
    for key in keys:
        value = error.get(key)
        if isinstance(value, str) and value:
            return value[:MAX_MESSAGE_LENGTH]
    return ""


def error_of(document: JsonValue) -> dict[str, JsonValue]:
    """
    The error of a response, or of a provider's response body.

    :param document: The JSON: an object with an ``error``, an object that is itself the error, or a list of either.
    :returns: The error, or an empty object if there is none.
    """
    if isinstance(document, list) and document:
        # Google Gemini's errors, and an event stream's events, are lists.
        document = document[0]
    if not isinstance(document, dict):
        return {}
    error = document.get("error")
    if isinstance(error, dict):
        return error
    if isinstance(error, str):
        return {"message": error}
    return document


def journal_failure(response: JsonValue) -> JournalFailure:
    """
    Why a journaled request failed, for a person to read.

    :param response: The journaled response's JSON: Smarter's own error, or a Proxy's, whose ``body`` is the
        provider's.
    :returns: The error's class, or the provider's type of error, and its message, each empty if there is none.
    """
    error = error_of(response)
    body = error.get("body")
    if error is response and body:
        error = error_of(body)
    retval = JournalFailure(
        error_class=first_text(error, ERROR_CLASS_KEYS), message=first_text(error, ERROR_MESSAGE_KEYS)
    )
    return retval


__all__ = ["MAX_MESSAGE_LENGTH", "JournalFailure", "journal_failure", "journal_message"]
