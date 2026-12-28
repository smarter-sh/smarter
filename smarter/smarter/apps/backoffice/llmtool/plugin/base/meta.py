"""
A plugin's PluginMeta: its id, its name, its owner and its class.

It is the row that a plugin's other rows point to, and that an LLMClient lists.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .common import (
    SmarterPluginError,
    should_log,
)
from .state import PluginState

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginMetaRecord(PluginState):
    """
    The part of a plugin that reads its ``PluginMeta`` row.

    The row is given, or found by the manifest's name and the plugin's owner. The plugin's :attr:`id` and :attr:`name`
    come from it.
    """

    @property
    def id(self) -> Optional[int]:
        """
        Return the id of the plugin's PluginMeta.

        :returns: The id, or None if the plugin does not exist yet.
        """
        return self._plugin_meta.id if self._plugin_meta else None  # type: ignore[reportAttributeAccessIssue,reportOptionalMemberAccess]

    @id.setter
    def id(self, value: int):
        """
        Set the plugin, by the id of its PluginMeta.

        Everything that the plugin held of another one is dropped.

        :param value: The id.
        :raises SmarterPluginError: If the plugin has no user profile, or there is no such plugin that the user may
            read.
        """
        if not self.user_profile:
            raise SmarterPluginError(
                "Configuration error: UserProfile must be set before initializing a plugin instance by its ORM model id."
            )
        self.reinitialize_plugin()
        self._plugin_meta = PluginMeta.objects.filter(id=value).with_read_permission_for(self.user).first()  # type: ignore
        if not self._plugin_meta:
            raise SmarterPluginError(
                f"PluginMeta with id {value} does not exist for plugin {self.formatted_pluginbase_class_name}."
            )

    @property
    def name(self) -> Optional[str]:
        """
        Return the plugin's name.

        :returns: The name, or None if the plugin does not exist yet.
        :raises SmarterPluginError: If the plugin's metadata is not a PluginMeta.
        """
        if self.plugin_meta:
            if not isinstance(self.plugin_meta, PluginMeta):
                raise SmarterPluginError(
                    f"Expected type of {PluginMeta} for self.plugin_meta, but got {type(self.plugin_meta)}."
                )
            return self.plugin_meta.name  # type: ignore[reportAttributeAccessIssue,reportOptionalMemberAccess]
        return None

    @property
    def metadata_class(self) -> Optional[str]:
        """
        Return the plugin's class.

        :returns: The class, e.g. ``static``, or None if the plugin does not exist yet.
        """
        return self.plugin_meta.plugin_class if self.plugin_meta else None

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Return the plugin's PluginMeta.

        If it isn't set, it is found by the manifest's name, in the account of the plugin's user.

        :returns: The row, or None if the plugin does not exist yet.
        """
        if self._plugin_meta:
            return self._plugin_meta
        if self.user_profile and self._manifest:
            # None for a plugin that does not exist yet, e.g. one that is about to be applied from a manifest.
            self._plugin_meta = PluginMeta.find_in_account(self.user_profile, self._manifest.metadata.name)

        return self._plugin_meta

    @property
    def plugin_meta_serializer(self) -> Optional[PluginMetaSerializer]:
        """
        Return the serializer of the PluginMeta, created on first use.

        :returns: The serializer, whose ``data`` is the manifest's ``metadata``.
        """
        if not self._plugin_meta_serializer:

            self._plugin_meta_serializer = PluginMetaSerializer(self.plugin_meta)
            if not self._plugin_meta_serializer:
                logger.warning(
                    "PluginMetaSerializer could not be created.",
                )
        return self._plugin_meta_serializer

    @property
    def plugin_meta_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the plugin's PluginMeta row, from its manifest.

        :returns: The values, or None if the plugin has no manifest or no owner.
        """
        if not self._plugin_meta_django_model:
            if self.user_profile and self._manifest:
                self._plugin_meta_django_model = {
                    "id": self.id,
                    "user_profile": self.user_profile,
                    "name": self._manifest.metadata.name,
                    "description": self._manifest.metadata.description,
                    "plugin_class": self._manifest.metadata.pluginClass,
                    "version": self._manifest.metadata.version,
                    "annotations": dict(self._manifest.metadata.annotations or {}),
                }
                # a manifest without sharing means the default, which is private.
                default_sharing = PluginMeta.default_sharing(self.user_profile)
                self._plugin_meta_django_model["sharing"] = self._manifest.spec.sharing or default_sharing
            else:
                logger.warning(
                    "UserProfile or manifest is not set. Cannot construct plugin meta Django model dictionary.",
                )
        return self._plugin_meta_django_model
