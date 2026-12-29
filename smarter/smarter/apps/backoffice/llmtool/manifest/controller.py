"""
Maps the kinds of plugin to their classes, and creates a plugin from its manifest, its PluginMeta or its name.

:class:`PluginController` is how code that doesn't know a plugin's kind, e.g. the harness and the REST api, gets the
plugin. The tables here have one entry for each kind of plugin: a new kind is added to each of them.
"""

from functools import cached_property
from typing import Dict, Optional, Union

from django.core.exceptions import MultipleObjectsReturned

from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.api import ApiPlugin
from smarter.apps.backoffice.llmtool.plugin.database import SqlPlugin
from smarter.apps.backoffice.llmtool.plugin.file.file_library import (
    FileLibraryPlugin,
)
from smarter.apps.backoffice.llmtool.plugin.image import ImageSearchPlugin
from smarter.apps.backoffice.llmtool.plugin.skill import SkillPlugin
from smarter.apps.backoffice.llmtool.plugin.static import StaticPlugin
from smarter.apps.backoffice.llmtool.plugin.web.websearch import WebsearchPlugin
from smarter.apps.core.account.membership import valid_resource_owners_for_user
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.manifest.controller import AbstractController
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.exceptions import SAMException
from smarter.lib.typing import SmarterDictType

# common plugin
from .models.api_plugin.model import SAMApiPlugin
from .models.common.plugin.model import SAMPluginCommon
from .models.file_library_plugin.model import SAMFileLibraryPlugin
from .models.image_search_plugin.model import SAMImageSearchPlugin
from .models.skill_plugin.model import SAMSkillPlugin
from .models.sql_plugin.model import SAMSqlPlugin
from .models.static_plugin.deprecated import SAMPlugin
from .models.static_plugin.model import SAMStaticPlugin
from .models.websearch_plugin.model import SAMWebsearchPlugin

VALID_MANIFEST_KINDS = [
    SAMKinds.STATIC_PLUGIN_V2.value,
    SAMKinds.STATIC_PLUGIN.value,
    SAMKinds.SQL_PLUGIN.value,
    SAMKinds.API_PLUGIN.value,
    SAMKinds.SKILL_PLUGIN.value,
    SAMKinds.WEBSEARCH_PLUGIN.value,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value,
    SAMKinds.FILE_LIBRARY_PLUGIN.value,
]
"""The kinds of manifest that the controller accepts: every kind of plugin, and the deprecated kind Plugin."""

PluginType = (
    type[ApiPlugin]
    | type[SqlPlugin]
    | type[StaticPlugin]
    | type[SkillPlugin]
    | type[WebsearchPlugin]
    | type[ImageSearchPlugin]
    | type[FileLibraryPlugin]
)
Plugins = Optional[
    Union[StaticPlugin, SqlPlugin, ApiPlugin, SkillPlugin, WebsearchPlugin, ImageSearchPlugin, FileLibraryPlugin]
]
SAMPluginType = (
    type[SAMApiPlugin]
    | type[SAMSqlPlugin]
    | type[SAMStaticPlugin]
    | type[SAMSkillPlugin]
    | type[SAMWebsearchPlugin]
    | type[SAMImageSearchPlugin]
    | type[SAMFileLibraryPlugin]
)
SAMPlugins = Optional[
    Union[
        dict,
        SAMPluginCommon,
        SAMApiPlugin,
        SAMSqlPlugin,
        SAMStaticPlugin,
        SAMSkillPlugin,
        SAMWebsearchPlugin,
        SAMImageSearchPlugin,
        SAMFileLibraryPlugin,
    ]
]
PLUGIN_MAP: dict[str, PluginType] = {
    SAMKinds.API_PLUGIN.value: ApiPlugin,
    SAMKinds.SQL_PLUGIN.value: SqlPlugin,
    SAMKinds.STATIC_PLUGIN_V2.value: StaticPlugin,
    SAMKinds.STATIC_PLUGIN.value: StaticPlugin,
    SAMKinds.SKILL_PLUGIN.value: SkillPlugin,
    SAMKinds.WEBSEARCH_PLUGIN.value: WebsearchPlugin,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: ImageSearchPlugin,
    SAMKinds.FILE_LIBRARY_PLUGIN.value: FileLibraryPlugin,
}
"""The plugin class of each kind of plugin."""


def build_plugin_meta_class_map() -> dict[str, PluginType]:
    """
    Return the plugin of each plugin class, the value of a manifest's ``metadata.pluginClass``.

    Each kind of plugin's class is smarter-types' table of plugins, :meth:`smarter_types.SAMKinds.plugins`.

    :returns: The map, e.g. ``"sql"`` to :class:`SqlPlugin`.
    """
    plugin_meta_class_map: dict[str, PluginType] = {}
    for sam_plugin in SAMKinds.plugins():
        plugin = PLUGIN_MAP[sam_plugin.kind.value]
        plugin_meta_class_map[sam_plugin.plugin_class.value] = plugin
    return plugin_meta_class_map


PLUGIN_META_CLASS_MAP: dict[str, PluginType] = build_plugin_meta_class_map()
"""The plugin class of each ``metadata.pluginClass``, which a PluginMeta stores."""

SAM_MAP: dict[str, SAMPluginType] = {
    SAMKinds.API_PLUGIN.value: SAMApiPlugin,
    SAMKinds.SQL_PLUGIN.value: SAMSqlPlugin,
    SAMKinds.STATIC_PLUGIN_V2.value: SAMStaticPlugin,
    SAMKinds.STATIC_PLUGIN.value: SAMPlugin,
    SAMKinds.SKILL_PLUGIN.value: SAMSkillPlugin,
    SAMKinds.WEBSEARCH_PLUGIN.value: SAMWebsearchPlugin,
    SAMKinds.IMAGE_SEARCH_PLUGIN.value: SAMImageSearchPlugin,
    SAMKinds.FILE_LIBRARY_PLUGIN.value: SAMFileLibraryPlugin,
}
"""The manifest's Pydantic model of each kind of plugin."""


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMPluginControllerError(SAMException):
    """Raised when a plugin can't be created from what the controller was given."""


class PluginController(AbstractController):
    """
    Creates a plugin of the right class from its manifest, its PluginMeta or its name.

    The manifest's ``kind``, or the PluginMeta's plugin class, chooses the class. When the controller has both a stored
    PluginMeta and a manifest, the plugin is loaded from the PluginMeta.

    .. code-block:: python

        controller = PluginController(user_profile=user_profile, plugin_meta=plugin_meta)
        plugin = controller.plugin
    """

    _manifest: SAMPlugins = None
    _plugin: Plugins = None
    _plugin_meta: Optional[PluginMeta] = None
    _name: Optional[str] = None

    def __init__(
        self,
        user_profile: UserProfile,
        manifest: SAMPlugins = None,
        plugin_meta: Optional[PluginMeta] = None,
        name: Optional[str] = None,
        **kwargs,
    ):
        """
        Initialize the controller from a manifest, or from a stored plugin's PluginMeta or name.

        :param user_profile: The profile of the plugin's owner.
        :param manifest: The plugin's manifest, as a dictionary or a Pydantic model. It can't be combined with
            ``plugin_meta``.
        :param plugin_meta: The stored plugin's PluginMeta.
        :param name: The stored plugin's name.
        :param kwargs: Passed to :class:`~smarter.apps.core.manifest.controller.AbstractController`.
        :raises SAMPluginControllerError: If both a manifest and a PluginMeta are given, if neither they nor a name are,
            or if the manifest's kind is not that of a plugin.
        """
        super().__init__(user_profile, **kwargs)
        logger.debug(
            "called with user_profile: %s, has manifest: %s, plugin_meta: %s, name: %s",
            user_profile,
            bool(manifest),
            plugin_meta,
            name,
        )
        if (bool(manifest) and bool(plugin_meta)) or (not bool(manifest) and not bool(plugin_meta) and not bool(name)):
            raise SAMPluginControllerError(
                f"One and only one of manifest or plugin_meta should be provided. Received? manifest: {bool(manifest)}, plugin_meta: {bool(plugin_meta)}, name: {bool(name)}."
            )
        if manifest and not isinstance(manifest, SAMPluginCommon):
            manifest = self._manifest_from_dict(manifest)

        if isinstance(manifest, SAMPluginCommon):
            self._manifest = manifest
            logger.debug(
                "received manifest: %s",
                self._manifest.metadata.name,
            )
            if self._manifest.kind not in VALID_MANIFEST_KINDS:
                raise SAMPluginControllerError(
                    f"Manifest kind {self._manifest.kind} should be one of: {VALID_MANIFEST_KINDS}."
                )

        if isinstance(plugin_meta, PluginMeta):
            self._plugin_meta = plugin_meta
            logger.debug(
                "received plugin_meta: %s",
                self._plugin_meta.name,
            )

        if isinstance(name, str):
            self._name = name
            logger.debug("received name: %s", self._name)

        if self.ready:
            logger.debug(
                "initialized with account: %s, user_profile: %s, has manifest: %s, plugin_meta: %s, name: %s",
                self.account,
                self.user_profile,
                bool(self.manifest),
                self.plugin_meta,
                self.name,
            )
        else:
            logger.warning(
                "initialized but not ready. account: %s, user_profile: %s, has manifest: %s, plugin_meta: %s, name: %s",
                self.account,
                self.user_profile,
                bool(self.manifest),
                self.plugin_meta,
                self.name,
            )

    def _manifest_from_dict(self, manifest: SAMPlugins) -> SAMPluginCommon:
        """
        Convert a plugin manifest that was given as a dict to the SAM model of its kind.

        :param manifest: The manifest, as a dict.
        :returns: The manifest, as the SAM model of its ``kind``.
        :raises SAMPluginControllerError: If the manifest is not a dict, or has no ``kind``, or its
            ``kind`` is not a plugin's.
        """
        if not isinstance(manifest, dict):
            raise SAMPluginControllerError(
                f"Manifest should descend from {SAMPluginCommon}. Received? {type(manifest)}."
            )
        if "kind" not in manifest:
            raise SAMPluginControllerError("Manifest dict should contain 'kind' key to determine the plugin type.")
        if manifest["kind"] not in VALID_MANIFEST_KINDS:
            raise SAMPluginControllerError(
                f"Manifest kind {manifest['kind']} should be one of: {VALID_MANIFEST_KINDS}."
            )
        SAMPluginCls = self.sam_map[manifest["kind"]]
        logger.debug(
            "received %s manifest as dict, converting to %s.",
            manifest["kind"],
            SAMPluginCls.__name__,
        )
        sam_manifest = SAMPluginCls(**manifest)  # type: ignore[call-arg]
        return sam_manifest

    @property
    def formatted_class_name(self) -> str:
        """Return the class name, formatted for the log."""
        class_name = f"{__name__}.{PluginController.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    ###########################################################################
    # Abstract property implementations
    ###########################################################################
    @property
    def manifest(self) -> Optional[SAMPluginCommon]:
        """Return the plugin's manifest, if the controller was given one, or loaded one from its plugin."""
        return self._manifest  # type: ignore

    @property
    def name(self) -> Optional[str]:
        """Return the plugin's name: the one given, else that of the manifest's metadata."""
        if self._name:
            return self._name
        if self.manifest:
            self._name = self.manifest.metadata.name
        return self._name

    @property
    def plugin_meta(self) -> Optional[PluginMeta]:
        """
        Return the plugin's PluginMeta, found by its owner, name and class, and cached.

        :returns: The PluginMeta, or None if there is none, or its owner is not a valid resource owner for the user
            profile.
        """
        if not self._plugin_meta and self.user_profile and self.name and self.manifest:
            try:
                plugin_meta = PluginMeta.objects.get(
                    user_profile=self.user_profile, name=self.name, plugin_class=self.plugin_class
                )
                if not plugin_meta:
                    logger.debug(
                        "No PluginMeta found for user_profile %s, name %s, plugin_class %s",
                        self.user_profile,
                        self.name,
                        self.plugin_class,
                    )
                    return None
                if plugin_meta.user_profile not in valid_resource_owners_for_user(self.user_profile):
                    logger.warning(
                        "PluginMeta %s does not belong to a valid resource owner for user_profile %s",
                        plugin_meta,
                        self.user_profile,
                    )
                    return None
                self._plugin_meta = plugin_meta
                logger.debug("retrieved plugin_meta: %s", self._plugin_meta.name)
            except MultipleObjectsReturned:
                self._plugin_meta = PluginMeta.objects.get(
                    user_profile=self.user_profile, name=self.name, plugin_class=self.plugin_class
                )
            except PluginMeta.DoesNotExist:
                pass
        return self._plugin_meta

    @property
    def plugin_class(self) -> Optional[str]:
        """Return the plugin class of the manifest's kind, from smarter-types' table of plugins."""
        if not self.manifest or not self.manifest.kind:
            return None
        try:
            sam_plugin = SAMKinds.plugin(self.manifest.kind)
        except ValueError:
            return None
        return sam_plugin.plugin_class.value

    @property
    def plugin(self) -> Plugins:
        """
        Return the plugin.

        See :attr:`obj`.
        """
        return self.obj

    @cached_property
    def map(self) -> Dict[str, PluginType]:
        """Maps manifest kinds to their plugin classes."""
        return PLUGIN_MAP

    @cached_property
    def plugin_meta_class_map(self) -> Dict[str, PluginType]:
        """Maps PluginMeta ``plugin_class`` values to their plugin classes."""
        return PLUGIN_META_CLASS_MAP

    @cached_property
    def sam_map(self) -> Dict[str, SAMPluginType]:
        """Maps manifest kinds to their respective SAM plugin classes."""
        return SAM_MAP

    @property
    def obj(self) -> Plugins:
        """
        Return the plugin, created on first use from the PluginMeta if there is one, else from the manifest.

        :returns: The plugin, or None if there is neither, or the PluginMeta has no user profile to act as.
        :raises SAMPluginControllerError: If the PluginMeta's plugin class is not supported.
        """
        if self._plugin:
            return self._plugin
        if self._plugin_meta:
            Plugin = None
            if self.plugin_meta and self.plugin_meta.plugin_class in self.plugin_meta_class_map:
                Plugin = self.plugin_meta_class_map[self.plugin_meta.plugin_class]
            if not Plugin:
                plugin_class = self.plugin_meta.plugin_class if self.plugin_meta else "Unknown"
                raise SAMPluginControllerError(f"Plugin class {plugin_class} is not supported.")
            if self.plugin_meta and self.user_profile:
                self._plugin = Plugin(plugin_meta=self.plugin_meta, user_profile=self.user_profile)
            else:
                self._plugin = None
            if isinstance(self._plugin, SAMPluginCommon):
                self._manifest = self._plugin.manifest  # type: ignore[assignment]
        elif self.manifest:
            Plugin = self.map[self.manifest.kind]
            self._plugin = Plugin(manifest=self.manifest, user_profile=self.user_profile)  # type: ignore[call-arg]
        return self._plugin

    def model_dump_json(self) -> Optional[SmarterDictType]:
        """
        Return the plugin's manifest as a dict of JSON values.

        :returns: The manifest, or None if there is no plugin, or it has no manifest.
        """
        if self.plugin and self.plugin.manifest:
            manifest_json = self.plugin.manifest.model_dump_json()
            return json.loads(manifest_json)
        return None

    def get_model_titles(self) -> list[dict[str, str]]:
        """
        Return the name and type of each field annotation of the plugin's manifest model.

        :returns: ``[{"name": ..., "type": ...}, ...]``, or an empty list if there is no plugin, or it has no manifest.
        """
        if self.plugin and self.plugin.manifest:
            return [{"name": f, "type": str(t)} for f, t in self.plugin.manifest.__annotations__.items()]
        return []
