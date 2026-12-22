"""
The base class of every plugin.

:class:`PluginBase` combines the classes of this package, each of which holds one part of a plugin:

    - ``state``: its attributes, and what each kind of plugin must define.
    - ``meta``, ``selector`` and ``prompt``: its database rows, with their serializers.
    - ``readiness``: whether it is complete and valid.
    - ``caching``: its cached rows.
    - ``lifecycle``: creating, updating, saving, deleting and cloning it.
    - ``selection``: when a chat selects it, and what it adds to the system prompt.
    - ``tools``: its tool definition and its tool calls.
    - ``serialization``: its manifest, in JSON and YAML.
    - ``common``: the constants and the error class that these modules share.
"""

from typing import Optional, Type, TypeVar, Union

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base.common import (
    SmarterPluginError,
    should_log,
)
from smarter.apps.backoffice.llmtool.plugin.base.lifecycle import PluginLifecycle
from smarter.apps.backoffice.llmtool.plugin.base.selection import PluginSelection
from smarter.apps.backoffice.llmtool.plugin.base.serialization import (
    PluginSerialization,
)
from smarter.apps.backoffice.llmtool.plugin.base.tools import PluginTools
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.lib import logging
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


ArgumentType = TypeVar("ArgumentType")


def first_of_type(args: tuple, argument_type: Type[ArgumentType]) -> Optional[ArgumentType]:
    """
    Return the first positional argument of a type.

    :param args: The positional arguments.
    :param argument_type: The type to look for, e.g. ``User``.
    :returns: The argument, or None if there is none of that type.
    """
    for arg in args:
        if isinstance(arg, argument_type):
            return arg
    return None


# pylint: disable=too-many-instance-attributes,too-many-public-methods,too-many-ancestors
class PluginBase(PluginLifecycle, PluginSelection, PluginTools, PluginSerialization):
    """
    Abstract base class for Smarter plugins.

    This class provides a comprehensive framework for managing plugin lifecycle,
    including creation, updating, deletion, cloning, and serialization. It integrates
    with Django ORM models and serializers, and supports manifest-based initialization
    using Pydantic models or YAML/JSON representations.

    **Initialization Options:**

        - Via Pydantic model from a manifest broker (preferred).
        - By Django model plugin ID.
        - From YAML or JSON manifest representations.

    Responsibilities
    -----------------

        - Manages plugin metadata, selector, prompt, and data models.
        - Handles serialization to JSON and YAML formats compatible with Smarter API.
        - Supports OpenAI function calling schema for plugin tools.
        - Provides hooks for plugin selection logic and prompt customization.
        - Ensures validation and readiness of plugin components.
        - Integrates with Django signals for plugin lifecycle events.

    Usage
    -----

        - Subclass this base and implement all abstract properties and methods.
        - Use provided factory and utility methods for parameter and data conversion.
        - Leverage transaction management for safe database operations.

    Notes
    -----

        - All subclasses must define the plugin data class, serializer, and manifest handling.
        - This class expects a valid `UserProfile` for most operations.
        - Exceptions are raised for misconfiguration or invalid states.

    See the Smarter API documentation for details on plugin manifest structure and lifecycle.

    .. seealso::

        - :class:`abc.ABC`
        - :class:`smarter.common.mixins.SmarterHelperMixin`
    """

    # pylint: disable=too-many-arguments,too-many-branches
    def __init__(
        self,
        *args,
        user_profile: Optional[UserProfile] = None,
        selected: bool = False,
        api_version: Optional[str] = None,
        manifest: Optional[SAMPluginCommon] = None,
        plugin_id: Optional[int] = None,
        plugin_meta: Optional[PluginMeta] = None,
        data: Union[SmarterDictType, str, None] = None,
        name: Union[str, None] = None,
        **kwargs,
    ):
        """
        Initialize a PluginBase instance.

        Key features:

            - Lazy instantiation of class properties.
            - Supports multiple initialization methods including manifest, database model, and YAML/JSON.
            - Integrates with Django ORM for plugin metadata management.
            - Utilizes Pydantic models for manifest validation and serialization.
            - Provides hooks for plugin selection and prompt customization.
            - Ensures plugin readiness and validation before use.
            - Sends signals upon plugin creation or update.

        This constructor supports several ways to create a plugin object:

        - **Manifest-based initialization:**

            Pass a Pydantic model instance via the ``manifest`` argument. This is the preferred method and is typically used when loading plugins from a manifest broker.

        - **Database model initialization:**

            Provide a Django model plugin ID via ``plugin_id`` or a ``PluginMeta`` instance via ``plugin_meta`` to load an existing plugin from the database.

        - **YAML/JSON manifest initialization:**

            Supply a YAML or JSON string (or dictionary) via the ``data`` argument to create a plugin from a manifest representation.

        See ``./data/sample-plugins/everlasting-gobstopper.yaml`` for an example manifest.

        The constructor sets up internal state, initializes plugin properties, and triggers plugin creation or update logic as needed.
        It also sends signals when the plugin is ready.

        :param user_profile: The user profile associated with the plugin.
        :type user_profile: Optional[UserProfile]
        :param selected: Whether the plugin is initially selected.
        :type selected: bool
        :param api_version: The API version for the plugin manifest.
        :type api_version: Optional[str]
        :param manifest: A Pydantic model representing the plugin manifest.
        :type manifest: Optional[SAMPluginCommon]
        :param plugin_id: The Django ORM plugin ID.
        :type plugin_id: Optional[int]
        :param plugin_meta: The Django ORM PluginMeta instance.
        :type plugin_meta: Optional[PluginMeta]
        :param data: YAML/JSON manifest as a string or dictionary.
        :type data: Union[SmarterDictType, str, None]
        :param name: The name of the plugin.
        :type name: Optional[str]
        :param kwargs: Additional keyword arguments.
        """
        # user, user_profile and account come from the keyword arguments, or else
        # from the first positional argument of their type.
        user = kwargs.pop("user", None) or first_of_type(args, User)
        user_profile = user_profile or first_of_type(args, UserProfile)
        account = kwargs.pop("account", None) or first_of_type(args, Account)
        AccountMixin.__init__(self, *args, user=user, user_profile=user_profile, account=account, **kwargs)
        self._api_version = api_version or self.api_version
        self._selected = selected
        self._user_profile = user_profile

        self._metadata_class = None
        self._manifest = None
        self._pydantic_model = None

        self.reinitialize_plugin()

        self._params = None
        self._plugin_data = None
        self._plugin_data_serializer = None
        self._plugin_meta_django_model = None
        self._plugin_selector_django_model = None
        self._plugin_prompt_django_model = None

        #######################################################################
        # identifiers for existing plugins
        #######################################################################
        if plugin_id:
            self.id = plugin_id
        elif plugin_meta:
            self.id = plugin_meta.id  # type: ignore[reportAttributeAccessIssue,reportOptionalMemberAccess]
        elif name and self.user_profile:
            self._plugin_meta = self.find_plugin_meta(self.user_profile, name)

        #######################################################################
        # Smarter API Manifest based initialization
        #######################################################################
        if manifest:
            # we received a Pydantic model from a manifest broker.
            self._manifest = self.checked_manifest(manifest)
            self.create()
        elif data is not None:
            # we received a yaml or json string representation of a manifest.
            self._manifest = self.parsed_manifest(data)
            self.create()

        if self.ready:
            return None  # plugin is ready, no further action needed.
        else:
            logger.debug("Plugin is not ready. %r", self)

    def find_plugin_meta(self, user_profile: UserProfile, name: str) -> Optional[PluginMeta]:
        """
        Return the ``PluginMeta`` of this kind of plugin that the user can use by this name.

        :param user_profile: The user who names the plugin.
        :param name: The plugin's name.
        :returns: The row, or None for a plugin that does not exist yet, for example one that is about to be
            applied from a manifest.
        """
        plugin_meta = PluginMeta.find_in_account(user_profile, name)
        # a user's plugin names are unique, whatever the plugins' classes: a plugin of another
        # class with this name is not this plugin.
        metadata_class = getattr(type(self), "_metadata_class", None)
        if plugin_meta and metadata_class and plugin_meta.plugin_class != metadata_class:
            return None
        return plugin_meta

    def checked_manifest(self, manifest: SAMPluginCommon) -> SAMPluginCommon:
        """
        Return the manifest, if it is of this plugin's own type.

        :param manifest: The manifest that the constructor received.
        :returns: The same manifest.
        :raises TypeError: If it is another kind of plugin's manifest.
        """
        if not isinstance(manifest, self.SAMPluginType):
            raise TypeError(
                f"{self.formatted_pluginbase_class_name}__init__() expected manifest of type {self.SAMPluginType.__name__} but received {type(manifest)}."
            )
        return manifest

    def parsed_manifest(self, data: Union[SmarterDictType, str]) -> SAMPluginCommon:
        """
        Return the manifest that a YAML or JSON string, or a dictionary, describes.

        It also sets the plugin's :attr:`api_version` to the manifest's.

        :param data: The manifest.
        :returns: The Pydantic model of this plugin's type.
        :raises SAMValidationError: If it is another kind's manifest.
        """
        manifest_data = parse_manifest(data)
        self.api_version = manifest_data.get("apiVersion", self.api_version)
        if manifest_data.get(SAMKeys.KIND.value) != self.kind:
            raise SAMValidationError(f"Expected kind of {self.kind}, but got {manifest_data.get('kind')}.")
        return self.SAMPluginType.model_validate(manifest_data)

    def __str__(self) -> str:
        """
        Returns a string representation of the plugin, naming its concrete class.

        :return: String representation of the plugin.
        :rtype: str
        """
        return f"{self.__class__.__name__}[{id(self)}](name={self.name}, kind={self.kind}, user_profile={self.user_profile})"

    def __repr__(self) -> str:
        """
        Returns the developer representation of the plugin, which is the same as :meth:`__str__`.

        :return: Developer representation of the plugin.
        :rtype: str
        """
        return self.__str__()

    def __hash__(self) -> int:
        """
        Returns the hash of the plugin instance.

        :return: Hash of the plugin instance.
        :rtype: int
        """
        return hash((self.user_profile, self.kind, self.name))

    def __eq__(self, other: object) -> bool:
        """
        Compares two plugin instances for equality by user_profile, kind and name.

        :param other: The object to compare to.
        :type other: object
        :return: True if the plugin instances are equal, or ``NotImplemented`` if
            ``other`` is not a :class:`PluginBase`.
        :rtype: bool
        """
        if not isinstance(other, PluginBase):
            return NotImplemented
        return self.user_profile == other.user_profile and self.kind == other.kind and self.name == other.name


__all__ = [
    "PluginBase",
    "SmarterPluginError",
]
