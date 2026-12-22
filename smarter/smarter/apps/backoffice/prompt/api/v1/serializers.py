# pylint: disable=C0115
"""Django REST framework serializers for the API admin app."""

from rest_framework import serializers

from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.apps.backoffice.prompt.models import (
    Prompt,
    PromptHistory,
    PromptPluginUsage,
    PromptToolCall,
)


class PromptSerializer(serializers.ModelSerializer):
    """
    Serializer for the Prompt model, with all of its fields but ``visitor``, and its annotations.

    The prompt history names chat sessions, never the visitors whom they profile: see
    :mod:`smarter.apps.backoffice.visitor.visitors`.
    """

    # annotations is a property of MetaDataModel, not a column, so the model's fields leave it out.
    annotations = serializers.JSONField(required=False)

    class Meta:
        model = Prompt
        exclude = ["visitor"]


class ChatHistorySerializer(serializers.ModelSerializer):
    """Serializer for the PromptHistory model."""

    prompt = PromptSerializer(read_only=True)

    class Meta:
        model = PromptHistory
        fields = "__all__"


class PromptPluginUsageSerializer(serializers.ModelSerializer):
    """Serializer for the PromptPluginUsage model."""

    prompt = PromptSerializer(read_only=True)
    plugin = PluginMetaSerializer()

    class Meta:
        model = PromptPluginUsage
        fields = "__all__"


class PromptToolCallSerializer(serializers.ModelSerializer):
    """Serializer for the PromptToolCall model."""

    prompt = PromptSerializer(read_only=True)

    class Meta:
        model = PromptToolCall
        fields = "__all__"
