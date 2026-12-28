"""
Linking a chat session to the visitor whose profile it teaches, which is how a vote reaches a profile.

:func:`link_visitor` runs whenever a chat session starts or continues: the configuration api, the prompt api and the
feedback api all call it. It does nothing for an LLMClient that keeps neither profiles nor memories. With consent, it
finds or creates the visitor, refreshes their ``last_seen_at`` and ``consented_at`` when they are older than
:data:`LAST_SEEN_PRECISION`, and sets the session's ``Prompt.visitor``. Without consent, it unlinks the session from the
visitor it named, and leaves the profile: withdrawing consent stops the profile from learning, while forgetting
(:mod:`~smarter.apps.backoffice.visitor.visitors.forgetting`) deletes it.

Chat sessions are cached by their session key, so every change here also drops the cached copy:
:func:`save_prompt_visitor` writes the one column with a queryset update, which skips ``Prompt.save()``'s own lookups,
then invalidates the cache. :func:`invalidate_cached_sessions` does the same for all of a set of visitors' sessions,
before forgetting and retention delete them.
"""

from datetime import timedelta
from typing import Optional

from django.db.models import QuerySet
from django.utils import timezone

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.models.prompt import (
    get_cached_prompt_by_session_key,
)
from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .identity import ChatRequestType, requested_visitor_key

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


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


def invalidate_cached_sessions(visitors: QuerySet[Visitor]) -> None:
    """
    Drop the cached copies of the chat sessions that name some visitors, before the visitors are deleted.

    A session's cached copy still names its visitor after the database's session no longer does, so forgetting a
    visitor, or deleting an expired one, drops them.

    :param visitors: The visitors who are about to be deleted.
    """
    prompts = Prompt.objects.filter(visitor__in=visitors)
    session_keys = prompts.values_list("session_key", flat=True)
    for session_key in session_keys:
        get_cached_prompt_by_session_key.invalidate(session_key)  # type: ignore[attr-defined]


def link_visitor(request: ChatRequestType, prompt: Prompt) -> Optional[Visitor]:
    """
    Name, in a chat session, the visitor whose profile it teaches, creating the visitor on their first visit.

    Nothing happens for an LLMClient that keeps neither profiles nor memories (``spec.config.profile`` and
    ``spec.config.memory``). A request without consent unlinks the session from the visitor whom it named, and leaves
    their profile, which only :func:`~smarter.apps.backoffice.visitor.visitors.forgetting.forget_visitor` and the
    retention period delete.

    :param request: The chat's request, a configuration's, a prompt's or a vote's.
    :param prompt: The chat session.
    :returns: The visitor, or None if the session profiles nobody.
    """
    llmclient: LLMClient = prompt.llmclient
    if not llmclient.keeps_visitors:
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


__all__ = [
    "LAST_SEEN_PRECISION",
    "invalidate_cached_sessions",
    "link_visitor",
    "save_prompt_visitor",
]
