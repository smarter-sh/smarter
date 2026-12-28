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
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.platform.sam.kinds import names_of_kind
from smarter.lib import logging
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType

from .common import (
    SmarterPluginError,
    should_log,
)
from .lifecycle import PluginLifecycle
from .selection import PluginSelection
from .serialization import (
    PluginSerialization,
)
from .tools import PluginTools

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
    The base class of every kind of plugin.

    A plugin is a tool that an LLM calls for data, or to do something. It is several rows: its
    :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`, its selector, its prompt settings and its data. This
    class joins what every kind has in common:

    - :class:`~smarter.apps.backoffice.llmtool.plugin.base.lifecycle.PluginLifecycle`: creates, updates, deletes and
      clones it;
    - :class:`~smarter.apps.backoffice.llmtool.plugin.base.selection.PluginSelection`: decides whether a prompt offers
      it to the LLM;
    - :class:`~smarter.apps.backoffice.llmtool.plugin.base.tools.PluginTools`: defines its tool, and answers the LLM's
      calls;
    - :class:`~smarter.apps.backoffice.llmtool.plugin.base.serialization.PluginSerialization`: renders its manifest.

    A kind of plugin, e.g. :class:`~smarter.apps.backoffice.llmtool.plugin.static.StaticPlugin`, sets ``SAMPluginType``
    to its manifest's Pydantic model, and implements the ``plugin_data`` properties of
    :class:`~smarter.apps.backoffice.llmtool.plugin.base.state.PluginState`, :meth:`tool_call_fetch_plugin_response` and
    :meth:`example_manifest`.

    Two plugins are equal if they have the same owner, kind and name.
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
        Load a plugin from the database, or create or update it from a manifest.

        Give one of these:

        - ``plugin_id``, ``plugin_meta`` or ``name``: the plugin is loaded;
        - ``manifest``, a Pydantic model, or ``data``, the manifest as YAML, JSON or a dict: the plugin is created, or
          updated if its owner has one by that name.

        .. code-block:: python

            plugin = StaticPlugin(user_profile=user_profile, plugin_id=42)
            plugin = StaticPlugin(user_profile=user_profile, data=yaml_text)

        :param args: A ``User``, ``UserProfile`` or ``Account`` is used when the keyword argument is missing.
        :param user_profile: The plugin's owner, or the user who uses it.
        :param selected: Whether the plugin is already selected for the prompt.
        :param api_version: The manifest's api version.
        :param manifest: The manifest, as the Pydantic model of this kind of plugin.
        :param plugin_id: The id of the plugin's PluginMeta.
        :param plugin_meta: The plugin's PluginMeta.
        :param data: The manifest, as YAML, JSON or a dict.
        :param name: The plugin's name.
        :param kwargs: ``user`` and ``account``; the rest is passed on to ``AccountMixin``.
        :raises SmarterPluginError: If there is no plugin with the id that the user may read.
        :raises TypeError: If ``manifest`` is another kind's.
        :raises SAMValidationError: If ``data`` is another kind's manifest.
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
        manifest_kind = manifest_data.get(SAMKeys.KIND.value)
        # a manifest may use a deprecated name of the kind, e.g. Plugin for a StaticPlugin.
        if manifest_kind not in names_of_kind(self.kind):
            raise SAMValidationError(f"Expected kind of {self.kind}, but got {manifest_kind}.")
        return self.SAMPluginType.model_validate(manifest_data)

    def __str__(self) -> str:
        """Return the plugin's class, name, kind and owner."""
        return f"{self.__class__.__name__}[{id(self)}](name={self.name}, kind={self.kind}, user_profile={self.user_profile})"

    def __repr__(self) -> str:
        """Return the same as :meth:`__str__`."""
        return self.__str__()

    def __hash__(self) -> int:
        """
        Return the hash of the plugin's owner, kind and name.

        :returns: The hash, the same for equal plugins.
        """
        return hash((self.user_profile, self.kind, self.name))

    def __eq__(self, other: object) -> bool:
        """
        Return whether two plugins have the same owner, kind and name.

        :param other: The other plugin.
        :returns: True if they do, or ``NotImplemented`` if ``other`` is not a plugin.
        """
        if not isinstance(other, PluginBase):
            return NotImplemented
        return self.user_profile == other.user_profile and self.kind == other.kind and self.name == other.name


__all__ = [
    "PluginBase",
    "SmarterPluginError",
]
