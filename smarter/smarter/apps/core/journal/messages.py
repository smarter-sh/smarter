"""
What a person reads about how a past request ended: its message, or the reason for its failure.

A journal entry contains the whole response, which may be thousands of lines of JSON. The dashboard's Recent Activity
has room for one sentence, such as "LLMClient stackademy_sql applied successfully". This module finds that sentence.

**What it provides**

- :func:`journal_message` returns the message of a response, or the description of its error. The dashboard's Recent
  Activity and the CLI's usage history display it.
- :func:`journal_failure` returns a :class:`JournalFailure`, the type of an error and its message. The report of failed
  requests (:mod:`smarter.apps.backoffice.console.reports.errors`) displays both.

**How it works**

Smarter's own responses always have the same keys, but a Proxy's entry contains the response of an LLM provider, and
every provider describes an error in its own way. For example, a Proxy's request to OpenAI fails because its API key is
wrong:

1. The entry's response contains the provider's ``body``, with ``{"error": {"message": "Incorrect API key", "type":
   "invalid_request_error"}}``.
2. :func:`error_of` finds the error in the body.
3. :func:`first_text` looks for the type under each of :data:`ERROR_CLASS_KEYS` in turn, and for the message under each
   of :data:`ERROR_MESSAGE_KEYS`.

**Limits**

A text is cut off after :data:`MAX_MESSAGE_LENGTH` characters. A stack trace is never returned.
"""

from dataclasses import dataclass
from typing import Optional

from pydantic import JsonValue

from .enum import (
    SmarterJournalApiResponseErrorKeys,
    SmarterJournalApiResponseKeys,
)

MAX_MESSAGE_LENGTH = 200
"""The longest message of an entry, in characters.

A longer one is truncated.
"""


def journal_message(response: object) -> Optional[str]:
    """
    Return the message of a journaled response, or the description of its error.

    :param response: The journaled response, as JSON.
    :returns: The text, at most :data:`MAX_MESSAGE_LENGTH` characters long, or None if the response has neither.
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
    """
    Why a past request failed, in the two parts that a person needs: what kind of error it was, and what it said.

    :func:`journal_failure` creates one from a journal entry's response, whether the error came from Smarter or from the
    LLM provider behind a Proxy. The web console's report of failed requests shows it beside each request.

    **Fields**

    - ``error_class``: the type of the error, e.g. ``SAMBrokerNotFoundError`` from Smarter, or ``invalid_request_error``
      from a provider.
    - ``message``: the explanation, at most :data:`MAX_MESSAGE_LENGTH` characters long.

    Either is empty if the response doesn't contain it. The stack trace of the error is left out, because the report is
    for users.
    """

    error_class: str
    message: str


ERROR_CLASS_KEYS = ("errorClass", "type", "code", "status", "title")
"""Where an error says what it is, the most exact first: Smarter's, then the LLM providers'."""

ERROR_MESSAGE_KEYS = ("description", "message", "detail")
"""Where an error says why, Smarter's first, then the LLM providers'."""


def first_text(error: dict[str, JsonValue], keys: tuple[str, ...]) -> str:
    """
    Return the first value among some keys of an error that is a text.

    :param error: The error.
    :param keys: The keys, in the order in which to try them.
    :returns: The text, at most :data:`MAX_MESSAGE_LENGTH` characters long, or empty if none of the keys has one.
    """
    for key in keys:
        value = error.get(key)
        if isinstance(value, str) and value:
            return value[:MAX_MESSAGE_LENGTH]
    return ""


def error_of(document: JsonValue) -> dict[str, JsonValue]:
    """
    Return the error in a response, or in the body of a provider's response.

    :param document: The JSON: an object with an ``error``, an object that is itself the error, or a list that begins
        with either, such as Google Gemini's errors and the events of a stream.
    :returns: The error, or an empty object if ``document`` is neither an object nor such a list.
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
    Return why a journaled request failed.

    :param response: The journaled response, as JSON: Smarter's own error, or a Proxy's response, whose ``body`` is the
        provider's.
    :returns: The type of the error, and its message. Each is empty if the response has none.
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
