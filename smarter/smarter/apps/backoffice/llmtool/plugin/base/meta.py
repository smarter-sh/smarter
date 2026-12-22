"""A plugin's PluginMeta: its identity, name and owner."""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base.common import (
    SmarterPluginError,
    should_log,
)
from smarter.apps.backoffice.llmtool.plugin.base.state import PluginState
from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginMetaRecord(PluginState):
    """A plugin's ``PluginMeta`` row, its serializer, and the plugin's id and name, which come from it."""

    @property
    def id(self) -> Optional[int]:
        """
        Return the Django ORM PluginMeta id.

        :return: The id of the plugin.
        :rtype: Optional[int]
        """
        return self._plugin_meta.id if self._plugin_meta else None  # type: ignore[reportAttributeAccessIssue,reportOptionalMemberAccess]

    @id.setter
    def id(self, value: int):
        """
        Set the id of the plugin.

        :param value: The id to set.
        :type value: int

        :raises SmarterPluginError: If the UserProfile is not set or the PluginMeta does not exist.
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
        Return the name of the plugin.

        :return: The name of the plugin.
        :rtype: Optional[str]

        :raises SmarterPluginError: If the PluginMeta is not of the expected type.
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
        Return the metadata class, PluginMeta.plugin_class.

        :return: The metadata class name.
        :rtype: Optional[str]

        See also:

        - `smarter.apps.backoffice.llmtool.models.PluginMeta`
        """
        return self.plugin_meta.plugin_class if self.plugin_meta else None

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Return the plugin meta.

        :return: The plugin meta.
        :rtype: Optional[PluginMeta]

        .. note::

            This property will attempt to load the PluginMeta from the database
            if it has not already been set and if the UserProfile and manifest
            are available.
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
        Return the plugin meta serializer.

        :return: The plugin meta serializer.
        :rtype: Optional[PluginMetaSerializer]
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
        Return a dict for loading the plugin meta Django ORM model.

        :return: The plugin meta definition as a json object.
        :rtype: Optional[SmarterDictType]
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
