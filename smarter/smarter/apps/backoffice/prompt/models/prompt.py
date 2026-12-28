"""
The :class:`Prompt` model: a chat session with an LLMClient.

The module also provides :func:`get_cached_prompt_by_session_key`, with which each request finds its session.
"""

from cache_results import cache_results
from django.db import models

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_CHAT_SESSION_KEY_NAME
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


class Prompt(MetaDataWithOwnershipModel):
    """
    A chat session: one conversation of one person, or of an anonymous visitor, with an LLMClient.

    A session is identified by its :attr:`session_key`, which the client sends with each prompt. The key is a
    credential: whoever has it can read and continue the conversation, so it is never logged unmasked.

    :class:`~smarter.apps.backoffice.prompt.models.PromptHelper` creates the row when a conversation starts. The history
    purge deletes old sessions, with their messages, tool calls and files, unless :attr:`is_permanent` is set. A Prompt
    is also a SAM resource, of the kind Prompt, which can be described but not applied. Its owner is the LLMClient's.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Prompts"
        constraints = [
            models.UniqueConstraint(fields=[SMARTER_CHAT_SESSION_KEY_NAME, "url"], name="prompt_prompt_unique"),
        ]
        indexes = [
            # a user's latest session with an LLMClient: see PromptHelper.latest_session().
            models.Index(fields=["llmclient", "end_user", "-created_at"], name="prompt_end_user_idx"),
        ]

    objects = MetaDataWithOwnershipModelManager["Prompt"]()
    """The manager, whose querysets limit the sessions to those that a user may read or manage."""

    sharing = None  # type: ignore[assignment]
    """A chat session has no sharing of its own: None removes the inherited field."""

    session_key = models.CharField(max_length=255, blank=False, null=False, unique=True)
    """The session's key, which the client sends with each prompt.

    It is a credential for the conversation.
    """

    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, blank=False, null=False)
    """The LLMClient that the session is a conversation with."""

    ip_address = models.GenericIPAddressField(blank=False, null=False)
    """The IP address of the request that started the session."""

    user_agent = models.CharField(max_length=255, blank=False, null=False)
    """The ``User-Agent`` header of the request that started the session, truncated to the column's length."""

    url = models.URLField(blank=False, null=False)
    """The url of the request that started the session."""

    end_user = models.CharField(max_length=64, default="", blank=True)
    """
    The hash of the user whose session it is, or empty for an anonymous session.

    The user is one of the application that embeds the chat. The hash never changes: see
    :func:`smarter.apps.frontoffice.llmclient.end_users.end_user_key`.
    """

    visitor = models.ForeignKey(
        "visitor.Visitor", on_delete=models.SET_NULL, null=True, blank=True, related_name="prompts"
    )
    """
    The visitor whose profile the session teaches, or null for a person who isn't profiled.

    See :mod:`smarter.apps.backoffice.visitor.visitors`. Asking to be forgotten deletes the visitor, and leaves the
    session.
    """

    is_permanent = models.BooleanField(default=False)
    """
    Whether the history purge leaves the session alone.

    An app that keeps its conversations itself sets it, and deletes them with whatever they belong to. See
    :func:`smarter.apps.backoffice.prompt.tasks.history.purge_prompt_history`.
    """

    @property
    def is_billable_resource(self) -> bool:
        """
        Return whether the platform bills for the row, which it does for a chat session.

        :returns: True.
        """
        return True

    def __str__(self) -> str:
        # pylint: disable=E1136
        """
        Return the session's id, IP address and url.

        The text contains an IP address, which is personal data, so it does not belong in a log entry.

        :returns: The text, e.g. ``42 - 192.0.2.1 - https://example.com/``.
        """
        return f"{self.id} - {self.ip_address} - {self.url}"  # type: ignore[return]

    def delete(self, *args, **kwargs):
        """
        Delete the session, and its entry in the cache of :func:`get_cached_prompt_by_session_key`.

        :param args: Positional arguments of ``Model.delete()``.
        :param kwargs: Keyword arguments of ``Model.delete()``.
        """
        if self.session_key:
            get_cached_prompt_by_session_key.invalidate(self.session_key)  # type: ignore[attr-defined]
        super().delete(*args, **kwargs)


@cache_results(timeout=smarter_settings.subsystem_cache_chat_expiration or 300)
def get_cached_prompt_by_session_key(session_key: str) -> Prompt:
    """
    Return the Prompt of a chat session, from the cache or the database.

    Every prompt of a session looks up its Prompt, so it is cached. A missing Prompt raises, and so is never cached:
    PromptHelper creates it, and the next prompt of the session finds it.

    :param session_key: The chat session's key.
    :returns: The Prompt, with its LLMClient.
    :raises Prompt.DoesNotExist: If no session has the key.
    """
    return Prompt.objects.select_related("llmclient").get(session_key=session_key)
