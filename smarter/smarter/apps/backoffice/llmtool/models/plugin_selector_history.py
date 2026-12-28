"""Provides :class:`PluginSelectorHistory`, a record of each time that a plugin was selected, and its serializer."""

from django.db import models
from rest_framework import serializers

from smarter.lib import json
from smarter.lib.django.models import (
    TimestampedModel,
)

from .plugin_selector import PluginSelector, PluginSelectorSerializer


class PluginSelectorHistory(TimestampedModel):
    """
    A record of a plugin that was selected for a prompt.

    It has the search term that selected the plugin, if any, and the prompt's text or messages, so a plugin's author can
    see which prompts select it. ``session_key`` is the conversation's, if the task that writes the record was given it.
    """

    plugin_selector = models.ForeignKey(
        PluginSelector, on_delete=models.CASCADE, related_name="plugin_selector_history_plugin_selector"
    )
    search_term = models.CharField(max_length=255, blank=True, null=True, default="")
    messages = models.JSONField(
        help_text="The user prompt messages.", default=list, blank=True, null=True, encoder=json.SmarterJSONEncoder
    )
    # indexed: a chat session's history is read by its key, e.g. by the cli's configuration api.
    session_key = models.CharField(max_length=255, blank=True, null=True, default="", db_index=True)

    def __str__(self) -> str:
        """Return the plugin's name, and the search term."""
        return f"{str(self.plugin_selector.plugin.name)} - {self.search_term}"

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Plugin Selector History"


class PluginSelectorHistorySerializer(serializers.ModelSerializer):
    """The serializer of a :class:`PluginSelectorHistory`, with all of its fields, and its selector nested."""

    plugin_selector = PluginSelectorSerializer()

    # pylint: disable=C0115
    class Meta:
        model = PluginSelectorHistory
        fields = "__all__"
