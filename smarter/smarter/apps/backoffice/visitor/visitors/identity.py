"""
Who a visitor is: the id that the chat sends once the page says that they agreed, and the hash that stands for it.

Consent is given by the page, not by the platform: the page that embeds the chat passes ``profileConsent``, and only
then does the chat send :data:`VISITOR_HEADER` with each request, carrying a random id that it keeps in a cookie of the
page's own site. :func:`consented_visitor_id` reads that header. A missing header means no consent, and a value that
isn't an id (:data:`VISITOR_ID_PATTERN`) is ignored with a warning that doesn't log it.

:func:`requested_visitor_key` turns the request into the key that identifies the visitor in the database:

- **a signed-in user** of the embedding application is their chat sessions' ``end_user`` hash, so that their profile
  follows them across browsers and devices. Signing in is not consent: the header must still be there.
- **an anonymous visitor** is :func:`visitor_key`, an HMAC of the LLMClient's id and the random id, keyed with the
  platform's secret key and :data:`HASH_SALT`. Keyed, so that a database leak can't be matched against browsers' cookies;
  per LLMClient, so that one person's visits to two LLMClients can't be joined.

Nothing here writes to the database.
"""

import re
from typing import Optional, Union

from django.http import HttpRequest
from django.utils.crypto import salted_hmac
from rest_framework.request import Request

from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


VISITOR_HEADER = "X-Smarter-Visitor"
"""The http header in which the chat sends the visitor's random id, once the page says that they agreed to a profile."""

VISITOR_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
"""
A visitor's id: 16 to 128 letters, digits, underscores and hyphens.

The chat makes it from 16 random bytes, as base64url, so that nobody can guess another visitor's.
"""

ChatRequestType = Union[HttpRequest, Request]
"""A request of the chat: Django's, from the configuration and feedback apis, or REST framework's, from the prompt api."""

HASH_SALT = "smarter.apps.backoffice.visitor.visitors"
"""Keeps the hashes of :func:`visitor_key` apart from the platform's other keyed hashes."""


def visitor_key(llmclient_id: int, visitor_id: str) -> str:
    """
    Return the hash that stands for an anonymous visitor in the database.

    It is keyed with the platform's secret key, so that the ids in the database can't be matched with the cookies of
    browsers, and includes the LLMClient, so that a visitor of two LLMClients can't be recognized as one person.

    :param llmclient_id: The LLMClient's id.
    :param visitor_id: The random id in the visitor's cookie.
    :returns: 64 hexadecimal digits.
    """
    value = f"{llmclient_id}:{visitor_id}"
    digest = salted_hmac(HASH_SALT, value, algorithm="sha256")
    return digest.hexdigest()


def consented_visitor_id(request: ChatRequestType) -> Optional[str]:
    """
    Return the visitor's id, which the chat sends only when the page says that they agreed to be profiled.

    :param request: The chat's request.
    :returns: The id, or None if the request has none, or one that isn't an id.
    """
    visitor_id = request.headers.get(VISITOR_HEADER, "").strip()
    if not visitor_id:
        return None
    if not VISITOR_ID_PATTERN.match(visitor_id):
        logger.warning("ignored a %s header that is not a visitor id", VISITOR_HEADER)
        return None
    return visitor_id


def requested_visitor_key(request: ChatRequestType, llmclient: LLMClient, end_user: str) -> Optional[str]:
    """
    Return the key of the visitor whom the request names, if they agreed to be profiled.

    :param request: The chat's request.
    :param llmclient: The LLMClient.
    :param end_user: The ``end_user`` hash of the request's signed-in user, or empty for an anonymous visitor.
    :returns: The visitor's key, or None if the request gives no consent.
    """
    visitor_id = consented_visitor_id(request)
    if visitor_id is None:
        return None
    if end_user:
        return end_user
    key = visitor_key(llmclient.pk, visitor_id)
    return key


__all__ = [
    "VISITOR_HEADER",
    "VISITOR_ID_PATTERN",
    "HASH_SALT",
    "ChatRequestType",
    "visitor_key",
    "consented_visitor_id",
    "requested_visitor_key",
]
