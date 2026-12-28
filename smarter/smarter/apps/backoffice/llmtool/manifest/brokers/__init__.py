# pylint: disable=W0718
"""
The brokers of the kinds of plugin, one module for each.

This module has what they share: the exceptions, and the serializer of the ``get`` command. Their base class is
:class:`~smarter.apps.backoffice.llmtool.manifest.brokers.plugin_base.SAMPluginBaseBroker`.
"""

from rest_framework import serializers

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.core.account.models import UserProfile
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)
from smarter.lib.manifest.broker import SAMBrokerError


class SAMPluginBrokerError(SAMBrokerError):
    """Raised when a plugin's broker can't carry out a command."""

    @property
    def get_formatted_err_message(self):
        """Return the title of this kind of error, shown before its message."""
        return "Smarter API Plugin Manifest Broker Error"


class PluginSerializer(SmarterCamelCaseSerializer):
    """
    The serializer of the plugins that the cli's ``get`` command lists.

    It gives each plugin's name, class, version, dates, and its owner's email address.
    """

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
    """Raised when a connection's broker can't carry out a command."""

    @property
    def get_formatted_err_message(self):
        """Return the title of this kind of error, shown before its message."""
        return "Smarter API Connection Manifest Broker Error"
