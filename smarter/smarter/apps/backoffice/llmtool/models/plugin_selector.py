"""Provides :class:`PluginSelector`, which says when a plugin's tool is offered to the LLM, and its serializer."""

from typing import Union

from cache_results import cache_results
from django.db import models
from rest_framework import serializers

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.lib import json, logging
from smarter.lib.django.models import (
    TimestampedModel,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .plugin_meta import PluginMeta

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginSelector(TimestampedModel):
    """
    When a plugin's tool is offered to the LLM: ``spec.selector`` of its manifest.

    The directive ``always`` offers it in every prompt. ``search_terms`` offers it when the person's message contains
    one of the ``search_terms``, which keeps the tools of a prompt few. :class:`PluginSelectorHistory` records each time
    that a plugin was selected.
    """

    SELECT_DIRECTIVES = [
        (
            SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
        ),
        (
            SAMPluginCommonSpecSelectorKeyDirectiveValues.ALWAYS.value,
            SAMPluginCommonSpecSelectorKeyDirectiveValues.ALWAYS.value,
        ),
    ]
    """The directives, as the choices of the ``directive`` field."""

    plugin = models.OneToOneField(PluginMeta, on_delete=models.CASCADE, related_name="plugin_selector_plugin")
    directive = models.CharField(
        help_text="The selection strategy to use for this plugin.",
        max_length=255,
        default=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
        choices=SELECT_DIRECTIVES,
    )
    search_terms = models.JSONField(
        help_text="search terms in JSON format that, if detected in the user prompt, will incentivize Smarter to load this plugin.",
        default=list,
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )

    def __str__(self) -> str:
        """Return the directive, and the first 50 characters of the search terms."""
        search_terms = json.dumps(self.search_terms)[:50]
        return f"{str(self.directive)} - {search_terms}"

    def save(self, *args, **kwargs):
        """
        Save the PluginSelector, and replace its cached copy with the saved row.

        A plugin reads its PluginSelector from the cache. A copy cached before the save would
        otherwise be read back, e.g. by ``PluginBase.save()`` after an update, and written
        over the row, reverting what the manifest just applied.
        """
        super().save(*args, **kwargs)
        self.get_cached_selector_by_plugin(self.plugin, invalidate=True)

    @classmethod
    def get_cached_selector_by_plugin(
        cls, plugin: PluginMeta, invalidate: bool = False
    ) -> Union["PluginSelector", None]:
        """
        Return the PluginSelector of a plugin, from the cache if it is there.

        :param plugin: The plugin's metadata.
        :param invalidate: Clear the cached copy, and read it again.
        :returns: The PluginSelector.
        :raises PluginSelector.DoesNotExist: If the plugin has none.
        """

        @cache_results()
        def selector_by_plugin_id(plugin_id: int) -> Union["PluginSelector", None]:
            """
            Read the PluginSelector of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginSelector, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginSelector, which isn't cached.
            """
            try:
                retval = cls.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginSelector for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Selector not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"PluginSelector with plugin_id {plugin_id} does not exist.") from e

        if invalidate:
            selector_by_plugin_id.invalidate(plugin.id)  # type: ignore[union-attr]

        return selector_by_plugin_id(plugin.id)  # type: ignore[return-value]


class PluginSelectorSerializer(serializers.ModelSerializer):
    """The serializer of a :class:`PluginSelector`, with all of its fields."""

    # pylint: disable=C0115
    class Meta:
        model = PluginSelector
        fields = "__all__"
