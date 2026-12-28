"""A StaticPlugin's manifest and database rows: its PluginDataStatic and serializers."""

from typing import Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginDataStatic
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.serializers import PluginStaticSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .common import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class StaticPluginRecords(PluginBase):
    """A StaticPlugin's manifest and database rows: its PluginDataStatic and serializers."""

    SAMPluginType = SAMStaticPlugin
    _manifest: Optional[SAMStaticPlugin] = None
    _metadata_class: str = SAMPluginClasses.STATIC.value
    _plugin_data: Optional[PluginDataStatic] = None
    _plugin_data_serializer: Optional[PluginStaticSerializer] = None

    @property
    def manifest(self) -> Optional[SAMStaticPlugin]:
        """
        Return the plugin's manifest, as its Pydantic model.

        A plugin that was loaded from the database builds it from its rows, with :meth:`to_json`, the first time.

        :returns: The manifest, or None for a plugin that has neither a manifest nor rows.
        """
        if not self._manifest and self.ready:
            # if we don't have a manifest but we do have Django ORM data then
            # we can work backwards to the Pydantic model
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMStaticPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataStatic]:
        """
        Return the plugin's :class:`~smarter.apps.backoffice.llmtool.models.PluginDataStatic`.

        It is read from the cache or the database. A plugin that has a manifest, but no such row, creates the row from
        the manifest, and saves it.

        :returns: The row, or None for a plugin that does not exist yet.
        :raises PluginDataStatic.DoesNotExist: If the plugin exists, but has neither the row nor a manifest.
        """
        if self._plugin_data:
            return self._plugin_data

        if not self.plugin_meta:
            # new Plugin scenario, or a plugin that is not ready. there's nothing in the database yet.
            return None

        try:
            self._plugin_data = PluginDataStatic.get_cached_object(plugin=self.plugin_meta)  # type: ignore[call-arg]
            logger.debug(
                "retrieved existing PluginDataStatic from database.",
            )
            return self._plugin_data
        except PluginDataStatic.DoesNotExist:
            logger.debug(
                "no existing PluginDataStatic found in database for plugin_meta: %s",
                self.plugin_meta,
            )

        # we only want a preexisting manifest ostensibly sourced
        # from the cli, not a lazy-loaded
        if self._manifest and self.plugin_meta:
            # this is an update scenario. the Plugin exists in the database,
            # AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataStatic(**plugin_data_django_model)
            self._plugin_data.save()
            logger.debug(
                "created new instance of %s from manifest and plugin metadata.",
                self.plugin_data_class.__name__,
            )
        if self.plugin_meta:
            # we don't have a Pydantic model but we do have an existing
            # Django ORM model instance, so we can use that directly.
            logger.debug(
                "retrieving PluginDataStatic from database using plugin metadata.",
            )
            self._plugin_data = PluginDataStatic.get_cached_data_by_plugin(
                plugin=self.plugin_meta,
            )
        # new Plugin scenario. there's nothing in the database yet.
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataStatic]:
        """
        Return the Django model of the plugin's data.

        :returns: ``PluginDataStatic``.
        """
        return PluginDataStatic

    @property
    def plugin_data_serializer(self) -> PluginStaticSerializer:
        """
        Return the serializer of the plugin's data, created on first use.

        Its ``data`` is the plugin's data in camelCase, for the manifest.

        :returns: The ``PluginStaticSerializer``.
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginStaticSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginStaticSerializer]:
        """
        Return the class of the serializer of the plugin's data.

        :returns: ``PluginStaticSerializer``.
        """
        return PluginStaticSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the plugin's ``PluginDataStatic`` row, from its manifest.

        They are the PluginMeta, the description, and ``spec.data`` as ``static_data``.

        :returns: The values, or None if the plugin has no manifest.
        """
        # recast the Pydantic model to the PluginDataStatic Django ORM model
        if not self._manifest:
            return None
        # the description is presented to the LLM as the tool description. it is
        # metadata.description of the manifest. spec.data.description would be redundant.
        metadata = self._manifest.metadata
        description: Optional[str]
        if metadata and metadata.description:
            description = metadata.description
        elif self.plugin_meta:
            description = self.plugin_meta.description
        else:
            description = ""
        spec = self._manifest.spec
        if spec and spec.data:
            static_data = spec.data.staticData
        else:
            static_data = None
        return {
            "plugin": self.plugin_meta,
            "description": description,
            "static_data": static_data,
        }
