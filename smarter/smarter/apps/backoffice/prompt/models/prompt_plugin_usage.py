"""
The :class:`PromptPluginUsage` model: a use of a plugin in a chat session.

:mod:`smarter.apps.backoffice.prompt.tasks.history` writes the rows, and the prompt history's api returns them.
"""

from django.db import models

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .prompt import Prompt

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


class PromptPluginUsage(TimestampedModel):
    """One use of a plugin in a chat session."""

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Prompt Plugin Usage"

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    plugin = models.ForeignKey(PluginMeta, on_delete=models.CASCADE)
    """The plugin."""

    input_text = models.TextField(blank=True, null=True)
    """What the plugin was called with.

    It may quote the person, so it does not belong in a log entry.
    """

    def __str__(self) -> str:
        """
        Return the use's session and the plugin's name.

        :returns: The text, e.g. ``42 - sales_support``.
        """
        return f"{self.prompt.id} - {self.plugin.name}"  # type: ignore[return]
