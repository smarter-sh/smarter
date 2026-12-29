# pylint: disable=C0115
"""
Django REST framework serializers of the prompt history's REST api, ``/api/v1/prompts/history/``.

The views validate each serialized row with the models of :mod:`smarter.apps.backoffice.prompt.contract.history`.
"""

from rest_framework import serializers

from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.apps.backoffice.prompt.models import (
    Prompt,
    PromptPluginUsage,
    PromptToolCall,
)


class PromptSerializer(serializers.ModelSerializer):
    """
    Serializer for the Prompt model, with all of its fields but ``visitor`` and ``is_permanent``, and its annotations.

    The prompt history names chat sessions, never the visitors whom they profile: see
    :mod:`smarter.apps.backoffice.visitor.visitors`. ``is_permanent`` only concerns the history's purge.
    """

    # annotations is a property of MetaDataModel, not a column, so the model's fields leave it out.
    annotations = serializers.JSONField(required=False)

    class Meta:
        model = Prompt
        exclude = ["visitor", "is_permanent"]


class PromptPluginUsageSerializer(serializers.ModelSerializer):
    """Serializer of a :class:`~smarter.apps.backoffice.prompt.models.PromptPluginUsage`, with its session and plugin."""

    prompt = PromptSerializer(read_only=True)
    plugin = PluginMetaSerializer()

    class Meta:
        model = PromptPluginUsage
        fields = "__all__"


class PromptToolCallSerializer(serializers.ModelSerializer):
    """Serializer of a :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall`, with its session."""

    prompt = PromptSerializer(read_only=True)

    class Meta:
        model = PromptToolCall
        fields = "__all__"
