"""A plugin's state, and what each kind of plugin must define."""

from abc import ABC, abstractmethod
from functools import cached_property
from typing import Optional, Type

from django.db.models.query import QuerySet
from rest_framework import serializers
from smarter_types import SAMKinds

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginDataBase,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.plugin.base.common import (
    SMARTER_API_MANIFEST_COMPATIBILITY,
    SMARTER_API_MANIFEST_DEFAULT_VERSION,
)
from smarter.apps.backoffice.llmtool.serializers import (
    PluginMetaSerializer,
    PluginPromptSerializer,
    PluginSelectorSerializer,
)
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import UserProfile
from smarter.common.exceptions import SmarterValueError
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType


class PluginState(ABC, AccountMixin):
    """
    The attributes that a plugin holds, and the abstract properties that each kind of plugin implements.

    Every other class of this package inherits from it.
    """

    SAMPluginType: Type[SAMPluginCommon] = SAMPluginCommon
    answer_is_cacheable: bool = True
    """
    Whether an answer that used the plugin's tool may be cached, and given to the next person who asks the same.

    False for a tool whose result belongs to one chat session, e.g. a FileLibraryPlugin's links, which name it.
    """
    _api_version: str = SMARTER_API_MANIFEST_DEFAULT_VERSION
    _metadata_class: Optional[str] = None
    _manifest: Optional[SAMPluginCommon] = None
    _persisted_manifest: Optional[SAMPluginCommon] = None
    _pydantic_model: Optional[Type[SAMPluginCommon]] = SAMPluginCommon

    _plugin_meta: Optional[PluginMeta] = None
    _plugin_selector: Optional[PluginSelector] = None
    _plugin_prompt: Optional[PluginPrompt] = None
    _plugin_selector_history: Optional[QuerySet] = None
    _plugin_data: Optional[PluginDataBase] = None

    _plugin_prompt_serializer: Optional[PluginPromptSerializer] = None
    _plugin_selector_serializer: Optional[PluginSelectorSerializer] = None
    _plugin_meta_serializer: Optional[PluginMetaSerializer] = None
    _plugin_data_serializer: Optional[serializers.Serializer] = None
    _plugin_meta_django_model: Optional[SmarterDictType] = None
    _plugin_selector_django_model: Optional[SmarterDictType] = None
    _plugin_prompt_django_model: Optional[SmarterDictType] = None

    _selected: bool = False
    _params: Optional[SmarterDictType] = None

    _user_profile: Optional[UserProfile] = None

    def reinitialize_plugin(self):
        """
        Reset all plugin-related properties to ``None``.

        This method is used to clear the internal state of the plugin instance, including all cached
        references to Django ORM models, serializers, and other plugin-specific objects. It is typically
        called during initialization or when reloading a plugin to ensure that no stale data remains.

        The following attributes are reset:

            - ``_plugin_meta``: The plugin metadata model instance.
            - ``_plugin_selector``: The plugin selector model instance.
            - ``_plugin_prompt``: The plugin prompt model instance.
            - ``_plugin_selector_history``: The queryset for selector history.
            - ``_plugin_data``: The plugin data model instance.
            - ``_plugin_prompt_serializer``: The serializer for the plugin prompt.
            - ``_plugin_selector_serializer``: The serializer for the plugin selector.
            - ``_plugin_meta_serializer``: The serializer for the plugin metadata.

        This ensures that subsequent operations on the plugin will re-fetch or re-create these objects
        as needed, avoiding issues with outdated or invalid references.
        """
        self._plugin_meta = None
        self._plugin_selector = None
        self._plugin_prompt = None
        self._plugin_selector_history = None
        self._plugin_data = None
        self._plugin_prompt_serializer = None
        self._plugin_selector_serializer = None
        self._plugin_meta_serializer = None

    @property
    @abstractmethod
    def plugin_data_class(self) -> type[PluginDataBase]:
        """
        Return the Django ORM base class for plugin data.

        This abstract property must be implemented by all subclasses.
        It should return the Django model class that represents the plugin's data structure.
        This model is used for storing and retrieving plugin-specific data from the database.

        Subclasses should ensure that the returned class inherits from ``PluginDataBase`` and
        defines all necessary fields for the plugin's operation.

        :return: The Django ORM model class for plugin data.
        :rtype: type[PluginDataBase]

        :raises NotImplementedError: If not implemented in a subclass.

        Example::

            from smarter.apps.backoffice.llmtool.models import PluginDataBase

            class MyPluginData(PluginDataBase):
                # Define fields specific to MyPluginData
                pass

            foo = MyPlugin()
            assert foo.plugin_data_class == MyPluginData
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data(self) -> Optional[PluginDataBase]:
        """
        Return the plugin data as a Django ORM instance.

        This abstract property must be implemented by all subclasses of ``PluginBase``.
        It should return an instance of the Django model that represents the plugin's data.
        This instance is used for accessing and manipulating plugin-specific data stored in the database.

        :return: The Django ORM model instance for plugin data, or ``None`` if unavailable.
        :rtype: Optional[PluginDataBase]

        :raises NotImplementedError: If not implemented in a subclass.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_serializer(self) -> serializers.ModelSerializer:
        """
        Return the plugin data serializer for the plugin data Django ORM.

        :return: The serializer instance for the plugin data.
        :rtype: serializers.ModelSerializer

        :raises NotImplementedError: If not implemented in a subclass.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_serializer_class(self) -> type[serializers.ModelSerializer]:
        """
        Return the plugin data serializer class for the plugin data Django ORM.

        :return: The serializer class for the plugin data.
        :rtype: type[serializers.ModelSerializer]

        :raises NotImplementedError: If not implemented in a subclass.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the plugin data definition as a json object.

        :return: The plugin data definition as a dictionary, or ``None`` if the manifest is not available.
        :rtype: Optional[SmarterDictType]
        :raises NotImplementedError: If not implemented in a subclass.
        """
        raise NotImplementedError()

    @cached_property
    def formatted_pluginbase_class_name(self) -> str:
        """
        Return the formatted class name for logging.

        It depends only on the class, so it is formatted once.

        :return: The formatted class name.
        :rtype: str
        """
        return SmarterFormattedText.text(self.__class__.__name__)

    @property
    def params(self) -> Optional[SmarterDictType]:
        """
        Return the plugin parameters.

        :return: The plugin parameters.
        :rtype: Optional[SmarterDictType]

        :Example:
            ```python
            foo = MyPlugin()
            print(foo.params)
            {"key": "value"}
            ```
        """
        return self._params

    @params.setter
    def params(self, value: SmarterDictType):
        """
        Set the plugin parameters.

        :param value: The plugin parameters to set.
        :type value: dict
        """
        if not isinstance(value, dict):
            raise SmarterValueError("Plugin parameters must be a dictionary.")
        self._params = value

    @property
    def api_version(self) -> str:
        """
        Return the api version of the plugin.

        :return: The api version of the plugin.
        :rtype: str

        :raises SAMValidationError: If the api version is not valid.

        .. seealso::

            - `smarter.common.api.SmarterApiVersions`
            - `SMARTER_API_MANIFEST_COMPATIBILITY`
        """
        return self._api_version

    @api_version.setter
    def api_version(self, value: str):
        """
        Set the api version of the plugin.

        :param value: The api version to set.
        :type value: str

        :raises SAMValidationError: If the api version is not valid.

        .. seealso::

            - `smarter.common.api.SmarterApiVersions`
            - `SMARTER_API_MANIFEST_COMPATIBILITY`
        """
        if value not in SMARTER_API_MANIFEST_COMPATIBILITY:
            raise SAMValidationError(
                f"Invalid api version: {value}. Must be one of: {SMARTER_API_MANIFEST_COMPATIBILITY}"
            )
        self._api_version = value

    @property
    def kind(self) -> str:
        """
        Return the kind of the plugin.

        :return: The kind of the plugin.
        :rtype: str

        .. seealso::

            - `smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const.MANIFEST_KIND`

        :Example:

            ```python
            foo = MyPlugin()
            print(foo.kind)
            "SqlPlugin"
            ```
        """
        return MANIFEST_KIND

    @property
    def data_key(self) -> str:
        """
        Return the key of the plugin's data in its manifest's spec, e.g. ``sqlData`` for a SqlPlugin.

        The keys are smarter-types' table of plugins, :meth:`smarter_types.SAMKinds.plugins`.

        :return: The key, e.g. ``data`` for a static plugin, or ``fileLibraryData`` for a FileLibraryPlugin.
        :rtype: str
        """
        sam_plugin = SAMKinds.plugin(self.kind)
        return sam_plugin.data_key

    @property
    def manifest(self) -> Optional[SAMPluginCommon]:
        """
        Return the Pydandic model of the plugin.

        :return: The Pydantic model of the plugin, or ``None`` if unavailable.
        :rtype: Optional[SAMPluginCommon]
        """
        raise NotImplementedError
