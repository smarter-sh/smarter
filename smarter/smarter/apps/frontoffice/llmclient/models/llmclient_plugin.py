"""The LLMClientPlugin model, which links an LLMClient to its plugins."""

from typing import List, Optional, Type, overload

from cache_results import cache_results
from django.db import models

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.core.account.models import (
    UserProfile,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.parsing import parse_manifest
from smarter.lib.typing import SmarterDictType

from .llmclient import LLMClient

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientPlugin(TimestampedModel):
    """
    A link from an LLMClient to a plugin, which it offers the LLM as a tool.

    The links are the entries of the manifest's ``spec.plugins``. A row refers to the plugin's
    :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`. The plugin itself, a
    :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`, is loaded by
    :class:`~smarter.apps.backoffice.llmtool.manifest.controller.PluginController`.

    .. code-block:: python

        LLMClientPlugin.objects.create(llmclient=llmclient, plugin_meta=plugin_meta)
        plugins = LLMClientPlugin.plugins(llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient Plugins"
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "plugin_meta"], name="llmclient_llmclientplugin_unique"),
        ]

    #: The LLMClient that offers the plugin.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)
    #: The LLMClient's id: the foreign key's column, which Django adds. Declared for type checkers.
    llmclient_id: int

    #: The plugin's name, owner and other metadata.
    plugin_meta = models.ForeignKey(PluginMeta, on_delete=models.CASCADE)

    def __str__(self) -> str:
        """Return the LLMClient's url and the plugin's name, with a placeholder for either one that is missing."""
        url = "undefined llmclient"
        plugin_name = "undefined plugin"
        try:
            url = self.llmclient.url if self.llmclient else "undefined llmclient"
            plugin_name = self.plugin_meta.name if self.plugin_meta else "undefined plugin"
        except LLMClient.DoesNotExist:
            url = "undefined llmclient"
        except PluginMeta.DoesNotExist:
            plugin_name = "undefined plugin"
        return f"{url} - {plugin_name}"

    @property
    def plugin(self) -> Optional[PluginBase]:
        """
        The plugin, loaded as the administrator of the LLMClient's account.

        The :class:`~smarter.apps.backoffice.llmtool.manifest.controller.PluginController` that loads it is cached.

        :returns: The plugin, or None if the row has no LLMClient yet.
        :raises SmarterValueError: If the account has no administrator.
        """
        # llmclient_id, because reading self.llmclient when it is not set raises RelatedObjectDoesNotExist.
        if not self.llmclient_id:
            return None
        admin_user = UserProfile.admin_for_account(self.llmclient.user_profile.cached_account)
        if admin_user is None:
            raise SmarterValueError("LLMClientPlugin.plugin() failed to find admin user for llmclient account")
        user_profile = UserProfile.get_cached_object(invalidate=False, user=admin_user)

        # pylint: disable=W0613
        @cache_results()
        def get_cached_plugin_controller(
            account_id: int,
            user_id: int,
            plugin_meta_id: int,
            user_profile_id: int,
            class_name: str = self.__class__.__name__,
        ) -> PluginController:

            retval = PluginController(
                user_profile=user_profile,
                plugin_meta=self.plugin_meta,
            )
            logger.debug(
                "fetched and cached plugin controller for llmclient_id: %s, plugin_meta_id: %s",
                self.llmclient.id,
                self.plugin_meta.id,
            )
            return retval

        plugin_controller = get_cached_plugin_controller(
            account_id=self.llmclient.user_profile.cached_account.id,
            user_id=admin_user.id,  # type: ignore[union-attr]
            plugin_meta_id=self.plugin_meta.id,
            user_profile_id=user_profile.id,  # type: ignore[union-attr]
            class_name=self.__class__.__name__,
        )
        this_plugin = plugin_controller.plugin
        return this_plugin

    @overload
    @classmethod
    def load(cls: Type["LLMClientPlugin"], llmclient: LLMClient, data) -> "LLMClientPlugin": ...

    @overload
    @classmethod
    def load(cls: Type["LLMClientPlugin"], llmclient: None, data) -> None: ...

    @classmethod
    def load(cls: Type["LLMClientPlugin"], llmclient: Optional[LLMClient], data) -> Optional["LLMClientPlugin"]:
        """
        Create a plugin from a manifest, and link it to an LLMClient.

        The plugin belongs to the administrator of the LLMClient's account.

        :param llmclient: The LLMClient, or None.
        :param data: The plugin's manifest, in YAML or JSON.
        :returns: The new link, or None if there is no LLMClient.
        :raises SmarterValueError: If the account has no administrator, or the plugin can't be loaded.
        """
        if not llmclient:
            return None
        admin_user = UserProfile.admin_for_account(llmclient.user_profile.cached_account)
        if admin_user is None:
            raise SmarterValueError("LLMClientPlugin.plugin() failed to find admin user for llmclient account")
        user_profile = UserProfile.get_cached_object(invalidate=False, user=admin_user)
        manifest = parse_manifest(data)
        # PluginController converts the manifest dict to the model of its kind, e.g. SAMStaticPlugin,
        # which the plugin classes require, rather than the SAMPluginCommon base model.
        plugin_controller = PluginController(user_profile=user_profile, manifest=manifest)
        plugin = plugin_controller.plugin
        if not plugin or plugin.plugin_meta is None:
            raise SmarterValueError("LLMClientPlugin.load() failed to load plugin from data file")
        return cls.objects.create(llmclient=llmclient, plugin_meta=plugin.plugin_meta)

    @classmethod
    def plugins(cls, llmclient: Optional[LLMClient]) -> List[PluginBase]:
        """
        Return the plugins of an LLMClient, loaded as the administrator of its account.

        A plugin that fails to load, e.g. a SQL plugin whose data was deleted along with its SqlConnection, is logged as
        an error and skipped, so that it doesn't cause every prompt of the LLMClient to fail.

        :param llmclient: The LLMClient, or None.
        :returns: The plugins. The list is empty if there is no LLMClient.
        :raises SmarterValueError: If the account has no administrator.
        """
        if not llmclient:
            return []
        llmclient_plugins = cls.objects.filter(llmclient=llmclient).select_related("plugin_meta")
        admin_user = UserProfile.admin_for_account(llmclient.user_profile.cached_account)
        if admin_user is None:
            raise SmarterValueError("LLMClientPlugin.plugin() failed to find admin user for llmclient account")
        user_profile = UserProfile.get_cached_object(invalidate=False, user=admin_user)
        retval: List[PluginBase] = []
        for llmclient_plugin in llmclient_plugins:
            try:
                plugin_controller = PluginController(
                    user_profile=user_profile,
                    plugin_meta=llmclient_plugin.plugin_meta,
                )
                plugin = plugin_controller.plugin
            except Exception:  # pylint: disable=broad-exception-caught
                logger.error(
                    "skipping plugin %s of llmclient %s, which failed to load",
                    llmclient_plugin.plugin_meta.name,
                    llmclient.name,
                    exc_info=True,
                )
                continue
            if not plugin:
                logger.error(
                    "skipping plugin %s of llmclient %s, which did not load",
                    llmclient_plugin.plugin_meta.name,
                    llmclient.name,
                )
                continue
            retval.append(plugin)
        return retval

    # pylint: disable=W0221
    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, llmclient: Optional[LLMClient] = None, **kwargs
    ) -> models.QuerySet["LLMClientPlugin"]:
        """
        Return an LLMClient's links to its plugins, from the cache if available.

        :param invalidate: Whether to clear the cached list first.
        :param llmclient: The LLMClient. Without it, the links of every LLMClient are returned.
        :param kwargs: Unused. Accepted for compatibility with the base class.
        :returns: The links, with their plugins and owners loaded.
        """

        @cache_results()
        def _get_plugins_for_llmclient_id(
            llmclient_id: int, class_name: str = cls.__name__
        ) -> models.QuerySet["LLMClientPlugin"]:
            """
            Query an LLMClient's links to its plugins.

            The result is cached.

            :param llmclient_id: The LLMClient's id.
            :param class_name: The model's name, which is part of the cache key.
            :returns: The links, with their plugins and owners loaded.
            """
            logger.debug("called with llmclient=%s, invalidate=%s", llmclient, invalidate)

            retval = cls.objects.filter(llmclient_id=llmclient_id).select_related(
                "plugin_meta",
                "plugin_meta__user_profile",
                "plugin_meta__user_profile__user",
                "plugin_meta__user_profile__account",
                "llmclient__user_profile",
                "llmclient__user_profile__user",
                "llmclient__user_profile__account",
            )
            logger.debug(
                "fetched and cached %s plugins for llmclient_id: %s",
                len(retval),
                llmclient_id,
            )
            return retval

        if invalidate and llmclient:
            _get_plugins_for_llmclient_id.invalidate(llmclient_id=llmclient.id, class_name=cls.__name__)  # type: ignore[union-attr]

        if llmclient:
            return _get_plugins_for_llmclient_id(llmclient_id=llmclient.id, class_name=cls.__name__)  # type: ignore[return-value]

        return super().get_cached_objects(invalidate=invalidate)  # type: ignore[return-value]

    @classmethod
    def plugins_json(cls, llmclient: LLMClient) -> List[Optional[SmarterDictType]]:
        """
        Return the plugins of an LLMClient as dictionaries that can be serialized to JSON.

        :param llmclient: The LLMClient.
        :returns: The ``to_json()`` of each plugin that :meth:`plugins` returns.
        """
        retval = []
        for plugin in cls.plugins(llmclient):
            retval.append(plugin.to_json())
        return retval


__all__ = [
    "LLMClientPlugin",
]
