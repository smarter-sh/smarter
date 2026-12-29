"""Provides :class:`PluginPrompt`, a plugin's prompt settings."""

from typing import Union

from cache_results import cache_results
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.models import (
    TimestampedModel,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .plugin_meta import PluginMeta

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginPrompt(TimestampedModel):
    """
    A plugin's prompt settings: ``spec.prompt`` of its manifest.

    They are the LLM provider and model, the system prompt, the temperature, and the most tokens in the answer. The
    system prompt tells the LLM how to use the plugin's data.
    """

    plugin = models.OneToOneField(PluginMeta, on_delete=models.CASCADE, related_name="plugin_prompt_plugin")
    provider = models.TextField(
        help_text="The name of the LLM provider for the plugin. Example: 'openai'.",
        null=True,
        blank=True,
        default=smarter_settings.llm_default_provider,
    )
    system_role = models.TextField(
        help_text="The role of the system in the conversation.",
        null=True,
        blank=True,
        default="You are a helful assistant.",
    )
    model = models.CharField(
        help_text="The model to use for the completion.", max_length=255, default=smarter_settings.llm_default_model
    )
    temperature = models.FloatField(
        help_text="The higher the temperature, the more creative the result.",
        default=smarter_settings.llm_default_temperature,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
    )
    max_completion_tokens = models.IntegerField(
        help_text="The maximum number of tokens for both input and output.",
        default=smarter_settings.llm_default_max_tokens,
        validators=[MinValueValidator(0), MaxValueValidator(8192)],
    )

    def __str__(self) -> str:
        """Return the plugin's name."""
        return str(self.plugin.name)

    def save(self, *args, **kwargs):
        """
        Save the PluginPrompt, and replace its cached copy with the saved row.

        A plugin reads its PluginPrompt from the cache. A copy cached before the save would
        otherwise be read back, e.g. by ``PluginBase.save()`` after an update, and written
        over the row, reverting what the manifest just applied.
        """
        super().save(*args, **kwargs)
        self.get_cached_prompt_by_plugin(self.plugin, invalidate=True)

    @classmethod
    def get_cached_prompt_by_plugin(cls, plugin: PluginMeta, invalidate: bool = False) -> Union["PluginPrompt", None]:
        """
        Return the PluginPrompt of a plugin, from the cache if it is there.

        :param plugin: The plugin's metadata.
        :param invalidate: Clear the cached copy, and read it again.
        :returns: The PluginPrompt.
        :raises PluginPrompt.DoesNotExist: If the plugin has none.
        """

        @cache_results()
        def prompt_by_plugin_id(plugin_id: int) -> Union["PluginPrompt", None]:
            """
            Read the PluginPrompt of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginPrompt, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginPrompt, which isn't cached.
            """
            try:
                retval = cls.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginPrompt for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Prompt not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"PluginPrompt not found for plugin_id: {plugin_id}") from e

        if invalidate:
            prompt_by_plugin_id.invalidate(plugin.id)  # type: ignore[union-attr]

        return prompt_by_plugin_id(plugin.id)  # type: ignore[return-value]
