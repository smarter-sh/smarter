# pylint: disable=W0718
"""Smarter API SqlPlugin Manifest handler."""

from rest_framework import serializers

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.api.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)
from smarter.lib.manifest.broker import SAMBrokerError


class SAMPluginBrokerError(SAMBrokerError):
    """Base exception for Smarter API Plugin Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The title of this kind of error, shown before its message."""
        return "Smarter API Plugin Manifest Broker Error"


class PluginSerializer(SmarterCamelCaseSerializer):
    """Django ORM model serializer for get()."""

    email = serializers.SerializerMethodField()

    def get_email(self, obj: PluginMeta):
        """
        Return the email address of the plugin owner's user.

        :param obj: The plugin.
        :returns: The email address, or None if the plugin has no user profile, or its user is not found.
        """
        if obj.user_profile:
            user_profile = UserProfile.get_cached_object(pk=obj.user_profile_id)  # type: ignore[union-attr]
            return user_profile.cached_user.email if user_profile.cached_user else None
        return None

    # pylint: disable=C0115
    class Meta:
        model = PluginMeta
        fields = ["name", "plugin_class", "version", "email", "created_at", "updated_at"]


class SAMConnectionBrokerError(SAMBrokerError):
    """Base exception for Smarter API Connection Broker handling."""

    @property
    def get_formatted_err_message(self):
        """The title of this kind of error, shown before its message."""
        return "Smarter API Connection Manifest Broker Error"
