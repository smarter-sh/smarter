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
        Return the Pydantic model representation of the plugin manifest.

        This property provides access to the plugin's manifest as a validated Pydantic model
        (:class:`SAMStaticPlugin`). If the manifest has not been set but the plugin is in a ready state,
        it will attempt to construct the manifest from the current plugin data using the ``to_json()`` method.

        Returns
        -------
        Optional[SAMStaticPlugin]
            The Pydantic model instance representing the plugin manifest, or ``None`` if unavailable.

        Notes
        -----
        This property is useful for accessing structured, validated manifest data regardless of whether
        the plugin was initialized from a manifest or from Django ORM data.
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
        Return the plugin data as a Django ORM instance.

        This property provides access to the plugin's data as a Django ORM model instance
        (:class:`PluginDataStatic`). The returned object represents the persistent state of the plugin's
        static data in the database.

        The property handles several scenarios:

        - If the plugin was initialized from a manifest and is associated with a database record,
          it will construct the ORM instance from the manifest data.
        - If the plugin is already present in the database but not initialized from a manifest,
          it retrieves the existing ORM instance directly.
        - If neither a manifest nor a database record exists, it returns ``None``.

        This property is useful for interacting with the plugin's data using Django's ORM features,
        such as querying, updating, or serializing the static data.

        Returns
        -------
        Optional[PluginDataStatic]
            The Django ORM instance representing the plugin's static data, or ``None`` if unavailable.

        Notes
        -----
        This property abstracts the logic for resolving the plugin's data source, ensuring that
        consumers of the property always receive a consistent ORM object when possible.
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
        Return the Django ORM class used for static plugin data.

        This property provides the class object for the Django model that represents
        the persistent storage of static plugin data. It is useful for introspection,
        type checking, and for scenarios where you need to interact with the model class
        directly (such as creating new instances, performing queries, or using Django's
        ORM features programmatically).

        The returned class is typically :class:`PluginDataStatic`, which defines the schema
        for storing static data associated with this plugin type.

        :return: The Django ORM class for static plugin data.
        :rtype: Type[PluginDataStatic]
        """
        return PluginDataStatic

    @property
    def plugin_data_serializer(self) -> PluginStaticSerializer:
        """
        Return the serializer instance for the plugin's static data.

        This property provides a serializer object (:class:`PluginStaticSerializer`) that is
        initialized with the current plugin data. The serializer is responsible for converting
        the Django ORM model instance to and from native Python datatypes, as well as validating
        and serializing the static data for use in APIs or other interfaces.

        If the serializer has not yet been created, it will be instantiated using the current
        plugin data. This ensures that the serializer always reflects the latest state of the
        plugin's static data.

        :return: The serializer instance for the plugin's static data, or ``None`` if the plugin data is unavailable.
        :rtype: PluginStaticSerializer

        Notes
        -----
        The serializer is useful for tasks such as rendering the plugin data as JSON, validating
        incoming data, or preparing the data for use in API responses.
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginStaticSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginStaticSerializer]:
        """
        Return the plugin data serializer class.

        This property provides direct access to the serializer class used for static plugin data.
        The serializer class is responsible for converting Django ORM model instances to and from
        native Python datatypes, as well as validating and serializing the static data for use in
        APIs or other interfaces.

        Accessing the serializer class is useful when you need to instantiate a new serializer,
        perform type checks, or customize serialization behavior for static plugin data.

        :return: The serializer class for static plugin data.
        :rtype: Type[PluginStaticSerializer]

        Notes
        -----
        This property does not return an instance, but rather the class itself, allowing for
        flexible instantiation and extension in advanced use cases.
        """
        return PluginStaticSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic model into a Django ORM-compatible dictionary.

        This property generates a dictionary representation of the plugin's static data,
        suitable for initializing or updating a Django ORM model instance (:class:`PluginDataStatic`).
        The dictionary includes all fields required by the ORM model, such as the plugin reference,
        description, and static data payload.

        The transformation is performed using the current Pydantic manifest model, if available.
        This allows for seamless conversion between validated manifest data and the persistent
        database representation used by Django.

        Returns
        -------
        Optional[SmarterDictType]
            A dictionary containing the fields necessary to create or update a
            :class:`PluginDataStatic` ORM instance, or ``None`` if the manifest is not available.

        Notes
        -----
        This property is useful for bridging the gap between Pydantic-based manifest validation
        and Django ORM persistence, enabling consistent data handling across both systems.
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
