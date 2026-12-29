"""
The :class:`PromptToolCall` model: a tool call that the LLM made in a chat session.

:mod:`smarter.apps.backoffice.prompt.tasks.history` writes the rows, and the prompt history's api and the chat's
configuration return them.
"""

from typing import Optional

from django.db import models

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.lib import json, logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .prompt import Prompt

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


class PromptToolCall(TimestampedModel):
    """
    One tool call that the LLM made in a chat session: what it asked for, and what the tool returned.

    The arguments, the output, the request and the response may quote the person, so none of them belongs in a log
    entry.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Prompt Tool Call History"

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    plugin = models.ForeignKey(PluginMeta, on_delete=models.CASCADE, blank=True, null=True)
    """The plugin that answered the call, or null for any other tool."""

    function_name = models.CharField(max_length=255, blank=True, null=True)
    """The name of the function that the LLM called."""

    message_id = models.CharField(max_length=64, default="", blank=True)
    """The ``smarter_message_id`` of the message that made the call.

    Empty for a call that is older than the ids.
    """
    resource_locator = models.CharField(max_length=255, default="", blank=True)
    """
    The record locator of the resource that answered the call.

    It is a plugin, MCPClient, Extension or Vectorsearch. Empty if a budget refused the call.
    """
    output = models.TextField(default="", blank=True)
    """What the tool returned, as the LLM received it.

    The response, below, is the LLM's.
    """
    function_args = models.TextField(blank=True, null=True)
    """
    The tool call's arguments, as the LLM sent them.

    Unbounded: a web search query or a list of URLs is routinely longer than 255 characters.
    """
    request = models.JSONField(
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    """The request to the LLM that led to the call."""

    response = models.JSONField(
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    """The LLM's response, which made the call."""

    @classmethod
    def get_cached_object(
        cls, invalidate: Optional[bool] = False, pk: Optional[int] = None, **kwargs
    ) -> Optional["PromptToolCall"]:
        """
        Return a tool call by its primary key, from the cache or the database.

        :param invalidate: Whether to drop the cached row first, and read the database.
        :param pk: The tool call's primary key.
        :param kwargs: Other arguments of ``TimestampedModel.get_cached_object()``.
        :returns: The tool call, or None if there is none.
        """
        cached = super().get_cached_object(invalidate=invalidate, pk=pk, **kwargs)
        return cached if isinstance(cached, cls) else None

    def __str__(self) -> str:
        """
        Return the call's session, and the name of its plugin, or of its function if no plugin answered it.

        :returns: The text, e.g. ``42 - get_weather``.
        """
        if self.plugin:
            name = f"{self.prompt.id} - {self.plugin.name}"  # type: ignore[return]
        else:
            name = f"{self.prompt.id} - {self.function_name}"  # type: ignore[return]
        return name
