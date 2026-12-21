"""
The visitors whose tastes an LLMClient profiles: who they are, their consent, and forgetting them.

An LLMClient whose manifest turns on ``spec.config.profile`` learns each visitor's tastes from their likes and
dislikes. It profiles only the visitors whose page says that they agreed to it. The page says so by giving the chat
``profileConsent``, and the chat then sends the :data:`VISITOR_HEADER` header with each request:

- **An anonymous visitor** is the random id in the header, which the chat keeps in a cookie of the page's own site.
  The database holds only its keyed hash, :func:`visitor_key`, which includes the LLMClient, so that a person who
  visits two LLMClients is two visitors.
- **A signed-in user** of the application that embeds the chat is their chat sessions' ``end_user`` hash, so that
  their profile follows them from device to device. Signing in isn't consent: the header must be there too.

A request without the header profiles nobody, and the session no longer teaches the profile of the visitor whom it
named. :func:`forget_visitor` deletes a visitor and their profile, at their request, and :func:`purge_expired_visitors`
those whose last visit is older than the LLMClient's ``retentionDays``. The journal never names a visitor.
"""

import re
from datetime import timedelta
from typing import Optional, Union

from django.http import HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.request import Request

from smarter.apps.llmclient.manifest.models.llmclient.profile import (
    DEFAULT_RETENTION_DAYS,
)
from smarter.apps.llmclient.models import LLMClient
from smarter.apps.prompt.models import Prompt, Visitor
from smarter.apps.prompt.models.prompt import get_cached_prompt_by_session_key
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

HASH_SALT = "smarter.apps.prompt.visitors"
"""Keeps the hashes of :func:`visitor_key` apart from the platform's other keyed hashes."""

LAST_SEEN_PRECISION = timedelta(hours=1)
"""How stale a visitor's ``last_seen_at`` may grow before a request writes it again, so that each prompt needn't."""


def save_prompt_visitor(prompt: Prompt, visitor: Optional[Visitor]) -> None:
    """
    Save the visitor whom a chat session names, and drop the session's cached copy, which names the old one.

    :param prompt: The chat session.
    :param visitor: The visitor, or None.
    """
    prompt.visitor = visitor
    # an update of the one column, without Prompt.save(), which also checks and caches the session's name.
    Prompt.objects.filter(pk=prompt.pk).update(visitor=visitor)
    get_cached_prompt_by_session_key.invalidate(prompt.session_key)  # type: ignore[attr-defined]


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


def link_visitor(request: ChatRequestType, prompt: Prompt) -> Optional[Visitor]:
    """
    Name, in a chat session, the visitor whose profile it teaches, creating the visitor on their first visit.

    Nothing happens for an LLMClient that keeps no profiles. A request without consent unlinks the session from the
    visitor whom it named, and leaves their profile, which only :func:`forget_visitor` and the retention period delete.

    :param request: The chat's request, a configuration's, a prompt's or a vote's.
    :param prompt: The chat session.
    :returns: The visitor, or None if the session profiles nobody.
    """
    llmclient: LLMClient = prompt.llmclient
    if not llmclient.profiles_visitors:
        return None
    key = requested_visitor_key(request, llmclient, prompt.end_user)
    if key is None:
        if prompt.visitor_id is not None:  # type: ignore[attr-defined]
            save_prompt_visitor(prompt, None)
            logger.info("prompt %s no longer profiles its visitor", prompt.pk)
        return None
    now = timezone.now()
    visitor, created = Visitor.objects.get_or_create(
        llmclient=llmclient,
        key=key,
        defaults={"signed_in": bool(prompt.end_user), "consented_at": now, "last_seen_at": now},
    )
    if created:
        logger.info("llmclient %s has a new visitor %s", llmclient.pk, visitor.pk)
    elif now - visitor.last_seen_at > LAST_SEEN_PRECISION:
        visitor.last_seen_at = now
        visitor.consented_at = now
        visitor.save(update_fields=["last_seen_at", "consented_at"])
    if prompt.visitor_id != visitor.pk:  # type: ignore[attr-defined]
        save_prompt_visitor(prompt, visitor)
    return visitor


def forget_visitor(request: ChatRequestType, llmclient: LLMClient, end_user: str) -> bool:
    """
    Delete the visitor whom the request names, and their profile, at their request.

    It works whether or not the LLMClient still keeps profiles, so that a visitor can always be forgotten. Their chat
    sessions and votes stay, and no longer name them.

    :param request: The chat's request.
    :param llmclient: The LLMClient.
    :param end_user: The ``end_user`` hash of the request's signed-in user, or empty for an anonymous visitor.
    :returns: True if there was a visitor to delete.
    """
    key = requested_visitor_key(request, llmclient, end_user)
    if key is None:
        return False
    visitors = Visitor.objects.filter(llmclient=llmclient, key=key)
    visitor = visitors.first()
    if visitor is None:
        return False
    visitor_id = visitor.pk
    # the sessions' cached copies name the visitor, whom the database's sessions no longer will.
    session_keys = Prompt.objects.filter(visitor=visitor).values_list("session_key", flat=True)
    for session_key in session_keys:
        get_cached_prompt_by_session_key.invalidate(session_key)  # type: ignore[attr-defined]
    visitor.delete()
    logger.info("llmclient %s forgot visitor %s", llmclient.pk, visitor_id)
    return True


def retention_days(llmclient: LLMClient) -> int:
    """
    Return how many days after a visitor's last visit the LLMClient keeps their profile.

    :param llmclient: The LLMClient.
    :returns: Its ``spec.config.profile.retentionDays``, or the default for one that no longer keeps profiles.
    """
    settings = llmclient.profile_settings()
    if settings is None:
        return DEFAULT_RETENTION_DAYS
    return settings.retentionDays


def purge_expired_visitors() -> int:
    """
    Delete the visitors, and their profiles, whose last visit is older than their LLMClient's retention period.

    :returns: How many visitors were deleted.
    """
    now = timezone.now()
    deleted = 0
    llmclient_ids = Visitor.objects.values_list("llmclient_id", flat=True).distinct()
    for llmclient in LLMClient.objects.filter(pk__in=list(llmclient_ids)):
        cutoff = now - timedelta(days=retention_days(llmclient))
        expired = Visitor.objects.filter(llmclient=llmclient, last_seen_at__lt=cutoff)
        count = expired.count()
        if count == 0:
            continue
        session_keys = Prompt.objects.filter(visitor__in=expired).values_list("session_key", flat=True)
        for session_key in session_keys:
            get_cached_prompt_by_session_key.invalidate(session_key)  # type: ignore[attr-defined]
        expired.delete()
        deleted += count
        logger.info("llmclient %s: deleted %s expired visitors", llmclient.pk, count)
    return deleted


__all__ = [
    "VISITOR_HEADER",
    "ChatRequestType",
    "consented_visitor_id",
    "forget_visitor",
    "link_visitor",
    "purge_expired_visitors",
    "requested_visitor_key",
    "retention_days",
    "visitor_key",
]
