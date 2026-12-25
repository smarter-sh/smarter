"""Prompt model for the prompt app."""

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
    """Prompt model."""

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

    #: A chat session has no sharing of its own: None removes the inherited field.
    sharing = None  # type: ignore[assignment]

    session_key = models.CharField(max_length=255, blank=False, null=False, unique=True)
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, blank=False, null=False)
    ip_address = models.GenericIPAddressField(blank=False, null=False)
    user_agent = models.CharField(max_length=255, blank=False, null=False)
    url = models.URLField(blank=False, null=False)

    #: The hash of the user whose session it is, a user of the application that embeds the chat, or empty for an
    #: anonymous session. It never changes: see :func:`smarter.apps.frontoffice.llmclient.end_users.end_user_key`.
    end_user = models.CharField(max_length=64, default="", blank=True)

    #: The visitor whose profile the session teaches, or null for a person who isn't profiled. See
    #: :mod:`smarter.apps.backoffice.visitor.visitors`. Asking to be forgotten deletes the visitor, and leaves the session.
    visitor = models.ForeignKey(
        "visitor.Visitor", on_delete=models.SET_NULL, null=True, blank=True, related_name="prompts"
    )

    #: Whether the history purge leaves the session alone, for an app that keeps its conversations itself, and deletes
    #: them with whatever they belong to. See :func:`smarter.apps.backoffice.prompt.tasks.history.purge_prompt_history`.
    is_permanent = models.BooleanField(default=False)

    @property
    def is_billable_resource(self) -> bool:
        """
        Indicates whether the model instance is considered a billable resource.

        This property can be overridden in subclasses to specify which models are billable.
        By default, it returns False, indicating that the base TimestampedModel is not billable.

        :returns: True if the instance is billable, False otherwise.
        :rtype: bool
        """
        return True

    def __str__(self) -> str:
        # pylint: disable=E1136
        return f"{self.id} - {self.ip_address} - {self.url}"  # type: ignore[return]

    def delete(self, *args, **kwargs):
        """
        Invalidate the cached Prompt of this session key, then delete the Prompt.

        :param args: Positional arguments passed to ``Model.delete()``.
        :param kwargs: Keyword arguments passed to ``Model.delete()``.
        """
        if self.session_key:
            get_cached_prompt_by_session_key.invalidate(self.session_key)  # type: ignore[attr-defined]
        super().delete(*args, **kwargs)


@cache_results(timeout=smarter_settings.subsystem_cache_chat_expiration or 300)
def get_cached_prompt_by_session_key(session_key: str) -> Prompt:
    """
    Return the Prompt of a chat session.

    Every prompt of a session looks up its Prompt, so it is cached. A missing Prompt
    raises, and so is never cached: PromptHelper creates it, and the next prompt of the
    session finds it.

    :param session_key: The chat session's key.
    :type session_key: str
    :returns: The session's Prompt.
    :rtype: Prompt
    :raises Prompt.DoesNotExist: If the session has no Prompt.
    """
    return Prompt.objects.select_related("llmclient").get(session_key=session_key)
