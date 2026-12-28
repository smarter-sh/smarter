"""
The attributes that a plugin holds, and what each kind of plugin must define.

It is the first of the classes that :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase` is made of: each of
the others adds one part, e.g. its selection or its tool.
"""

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

from .common import (
    SMARTER_API_MANIFEST_COMPATIBILITY,
    SMARTER_API_MANIFEST_DEFAULT_VERSION,
)


class PluginState(ABC, AccountMixin):
    """
    The attributes that a plugin holds, and the abstract properties that each kind of plugin implements.

    Every other class of this package inherits from it. The rows and serializers are None until a property first reads
    them.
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
        Drop the rows and the serializers that the plugin holds.

        The next use of each reads it again. The manifest is kept.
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
        Return the Django model of the plugin's data.

        :returns: A subclass of :class:`~smarter.apps.backoffice.llmtool.models.PluginDataBase`, e.g.
            ``PluginDataStatic``.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data(self) -> Optional[PluginDataBase]:
        """
        Return the row of the plugin's data.

        :returns: The row, an instance of :attr:`plugin_data_class`, or None if the plugin does not exist yet.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_serializer(self) -> serializers.ModelSerializer:
        """
        Return the serializer of the plugin's data.

        :returns: The serializer, whose ``data`` is that part of the manifest's ``spec``.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_serializer_class(self) -> type[serializers.ModelSerializer]:
        """
        Return the class of the serializer of the plugin's data.

        :returns: The serializer's class.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    @property
    @abstractmethod
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the row of the plugin's data, from its manifest.

        :returns: The values, or None if the plugin has no manifest.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError()

    @cached_property
    def formatted_pluginbase_class_name(self) -> str:
        """
        Return the name of the plugin's class, colored for error messages.

        :returns: The name.
        """
        return SmarterFormattedText.text(self.__class__.__name__)

    @property
    def params(self) -> Optional[SmarterDictType]:
        """
        Return the arguments with which the plugin's data is read.

        :returns: The arguments, or None if none were set.
        """
        return self._params

    @params.setter
    def params(self, value: SmarterDictType):
        """
        Set the arguments with which the plugin's data is read.

        :param value: The arguments, by name.
        :raises SmarterValueError: If they are not a dict.
        """
        if not isinstance(value, dict):
            raise SmarterValueError("Plugin parameters must be a dictionary.")
        self._params = value

    @property
    def api_version(self) -> str:
        """
        Return the api version of the plugin's manifest.

        :returns: The api version, e.g. ``smarter.sh/v1``.
        """
        return self._api_version

    @api_version.setter
    def api_version(self, value: str):
        """
        Set the api version of the plugin's manifest.

        :param value: One of
            :data:`~smarter.apps.backoffice.llmtool.plugin.base.common.SMARTER_API_MANIFEST_COMPATIBILITY`.
        :raises SAMValidationError: If it is any other.
        """
        if value not in SMARTER_API_MANIFEST_COMPATIBILITY:
            raise SAMValidationError(
                f"Invalid api version: {value}. Must be one of: {SMARTER_API_MANIFEST_COMPATIBILITY}"
            )
        self._api_version = value

    @property
    def kind(self) -> str:
        """
        Return the kind of the plugin's manifest.

        :returns: ``StaticPlugin``, unless the subclass says otherwise.
        """
        return MANIFEST_KIND

    @property
    def data_key(self) -> str:
        """
        Return the key of the plugin's data in its manifest's spec, e.g. ``sqlData`` for a SqlPlugin.

        The keys are smarter-types' table of plugins, :meth:`smarter_types.SAMKinds.plugins`.

        :returns: The key, e.g. ``data`` for a static plugin, or ``fileLibraryData`` for a FileLibraryPlugin.
        """
        sam_plugin = SAMKinds.plugin(self.kind)
        return sam_plugin.data_key

    @property
    def manifest(self) -> Optional[SAMPluginCommon]:
        """
        Return the Pydandic model of the plugin.

        :returns: The Pydantic model of the plugin, or ``None`` if unavailable.
        """
        raise NotImplementedError
