"""
Forget me: deleting a visitor and everything learned about them, at their request.

The chat offers "Forget me" when the LLMClient keeps profiles, and sends ``smarter_forget_me`` to the feedback api, which
calls :func:`forget_visitor`. The visitor is found exactly as a chat request finds them
(:mod:`~smarter.apps.backoffice.visitor.visitors.identity`), so a person can only ask to forget themselves. It works whatever the
LLMClient's settings are now, including after its owner turned profiles off, so that a person can always be forgotten.

Deleting the visitor deletes their preferences and the facts that the LLMClient remembers about them by cascade and unlinks their chat sessions, whose cached copies are dropped
first. Their sessions and votes stay, no longer naming anybody. The journal is untouched, and it never named a visitor.

The call answers whether there was anybody to forget, so the chat can tell the person.
"""

from smarter.apps.backoffice.visitor.models import Visitor
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .identity import ChatRequestType, requested_visitor_key
from .sessions import invalidate_cached_sessions

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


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
    invalidate_cached_sessions(visitors)
    visitor.delete()
    logger.info("llmclient %s forgot visitor %s", llmclient.pk, visitor_id)
    return True


__all__ = [
    "forget_visitor",
]
