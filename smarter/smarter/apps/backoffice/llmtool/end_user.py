"""
The user of an authenticated chat session, as the LLM's tools know them.

An application that embeds an LLMClient's chat can tell Smarter who its signed-in user is
(:mod:`smarter.apps.frontoffice.llmclient.end_users`). The LLM's tools may then need to know too, e.g. to look up the user's own
grades. This module carries the verified user from the prompt api to the tools:

1. The prompt api sets the user, for the length of the prompt, with :func:`end_user_context`.
2. The harness leaves out every tool that needs to know the user when there is none, so an anonymous visitor's LLM
   never learns that the tool exists.
3. Each kind of tool gets the user's id in its own way:

   - a SqlPlugin or an ApiPlugin whose manifest contains :data:`USER_ID_PLACEHOLDER`: Smarter replaces it
     (:func:`with_user_id`),
   - an MCPClient with ``sendUserId``: the :data:`END_USER_ID_HEADER` header of each tool call,
   - an Extension: ``context.caller.end_user_id``.

The LLM never sees the id, and never supplies it: whatever it passes for the reserved parameter is dropped. So a visitor
who talks the LLM into asking for somebody else's data still gets their own.

A result that may depend on the user is cached with the user's key, :attr:`EndUser.key`, as part of its cache key. The id
itself is never stored, logged, or part of a cache key: logs show the placeholder in its place, and
:func:`redact_user_id` removes it from the messages of databases and apis.
"""

import contextlib
import re
import string
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import quote

USER_ID_PARAMETER = "smarter_user_id"
"""The reserved parameter that stands for the user's id in a SqlPlugin's or an ApiPlugin's manifest."""

USER_ID_PLACEHOLDER = "{" + USER_ID_PARAMETER + "}"
"""The reserved parameter as a manifest writes it: ``{smarter_user_id}``."""

END_USER_ID_HEADER = "X-Smarter-User-ID"
"""The http header that carries the user's id to an MCP server whose MCPClient has ``sendUserId``.

An MCPClient's manifest may not set it.
"""

HEADER_SAFE_CHARACTERS = string.punctuation.replace("%", "")
"""The punctuation that :func:`header_value` sends as it is: all of ASCII's but the percent sign, which it encodes with."""


@dataclass(frozen=True)
class EndUser:
    """
    The user of the application that embeds an LLMClient's chat.

    :ivar user_id: The user's id in that application, the token's ``sub`` claim. It is never stored or logged, so it is
        left out of the object's representation.
    :ivar key: The hash that stands for the user in the database and in cache keys. It is different for each LLMClient:
        see :func:`~smarter.apps.frontoffice.llmclient.end_users.end_user_key`.
    """

    user_id: str = field(repr=False)
    key: str


_end_user: ContextVar[Optional[EndUser]] = ContextVar("smarter_llmtool_end_user", default=None)
"""The user whose prompt this thread, or task, is answering, set by :func:`end_user_context`."""


@contextlib.contextmanager
def end_user_context(user: Optional[EndUser]) -> Generator[None]:
    """
    Make a user the one whose prompt the block answers.

    **Example usage**::

        with end_user_context(self.end_user):
            response = handler(user_profile, prompt, data)

    :param user: The verified user, or None for an anonymous session.
    :yields: Nothing.
    """
    token = _end_user.set(user)
    try:
        yield
    finally:
        _end_user.reset(token)


def current_end_user() -> Optional[EndUser]:
    """
    Return the user whose prompt is being answered.

    :returns: The user, or None for an anonymous session, or outside an :func:`end_user_context` block.
    """
    return _end_user.get()


def current_end_user_key() -> str:
    """
    Return the part of a cache key that stands for the user whose prompt is being answered.

    :returns: :attr:`EndUser.key`, or an empty string for an anonymous session.
    """
    user = current_end_user()
    if user is None:
        return ""
    return user.key


def mentions_user_id(value: Any) -> bool:
    """
    Return whether a part of a plugin's manifest contains :data:`USER_ID_PLACEHOLDER`.

    :param value: A string, or a list or dict, whose values are searched too.
    :returns: True if it does.
    """
    if isinstance(value, str):
        return USER_ID_PLACEHOLDER in value
    if isinstance(value, dict):
        return any(mentions_user_id(item) for item in value.values())
    if isinstance(value, list):
        return any(mentions_user_id(item) for item in value)
    return False


def with_user_id(value: Any, user_id: str, encode: Callable[[str], str] = str) -> Any:
    """
    Replace :data:`USER_ID_PLACEHOLDER` with the user's id.

    :param value: A string, or a list or dict, whose values are replaced too.
    :param user_id: The user's id.
    :param encode: Encodes the id for where it goes, e.g. :func:`header_value`. By default, it is used as it is.
    :returns: A copy of the value. Anything that is not a string, a list or a dict is returned as it is.
    """
    if isinstance(value, str):
        return value.replace(USER_ID_PLACEHOLDER, encode(user_id))
    if isinstance(value, dict):
        return {key: with_user_id(item, user_id, encode) for key, item in value.items()}
    if isinstance(value, list):
        return [with_user_id(item, user_id, encode) for item in value]
    return value


def header_value(user_id: str) -> str:
    """
    Return a user's id as an http header's value.

    A header holds visible ASCII characters. An id of those is sent as it is, e.g. ``auth0|5f7c8ec7c33c6c004bbafe82``.
    Any other character, a space and the percent sign are percent-encoded, so that no id can end the header, and the
    server can decode the original.

    :param user_id: The user's id.
    :returns: The header's value.
    """
    return quote(user_id, safe=HEADER_SAFE_CHARACTERS)


def path_segment(user_id: str) -> str:
    """
    Return a user's id as one segment of a url's path, percent-encoded.

    :param user_id: The user's id.
    :returns: The segment.
    :raises ValueError: If the id is ``.`` or ``..``, which would name another path.
    """
    if user_id in (".", ".."):
        raise ValueError("the user's id can't be part of a url's path")
    return quote(user_id, safe="")


def redact_user_id(text: str) -> str:
    """
    Replace the current user's id in a message that will be logged, e.g. a database's error, with the placeholder.

    It finds the id as it is, percent-encoded, as in a url, and escaped, as in a SQL query's string. The id must stand
    alone: user ``1`` leaves ``HTTP 401`` as it is.

    :param text: The message.
    :returns: The message without the id, or the same message for an anonymous session.
    """
    user = current_end_user()
    if user is None:
        return text
    with_quotes_doubled = user.user_id.replace("'", "''")
    with_backslashes_doubled = with_quotes_doubled.replace("\\", "\\\\")
    forms = {user.user_id, quote(user.user_id, safe=""), with_quotes_doubled, with_backslashes_doubled}
    for form in sorted(forms, key=len, reverse=True):
        # (?<!\w) and (?!\w) mean "no letter, digit or underscore just before, or just after".
        text = re.sub(rf"(?<!\w){re.escape(form)}(?!\w)", lambda match: USER_ID_PLACEHOLDER, text)
    return text


__all__ = [
    "END_USER_ID_HEADER",
    "USER_ID_PARAMETER",
    "USER_ID_PLACEHOLDER",
    "EndUser",
    "current_end_user",
    "current_end_user_key",
    "end_user_context",
    "header_value",
    "mentions_user_id",
    "path_segment",
    "redact_user_id",
    "with_user_id",
]
