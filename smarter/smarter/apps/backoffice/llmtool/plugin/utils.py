# pylint: disable=W0613
"""
Provides :class:`Plugins`, every plugin that a user has.

It loads each plugin with :class:`~smarter.apps.backoffice.llmtool.manifest.controller.PluginController`, so that one
plugin that can't be loaded doesn't hide the others.
"""

from typing import Iterator, Optional

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginDataValueError, PluginMeta
from smarter.apps.core.account.caching import get_cached_smarter_admin_user_profile
from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.typing import SmarterDictType

from .base import PluginBase


def should_log(level):
    """
    Return whether this module logs: while the PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PLUGIN_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class Plugins:
    """
    The plugins of a user, followed by those of the platform's admin.

    A plugin that cannot be loaded, e.g. because its data is missing, is logged and left out. A plugin that isn't ready
    is counted and iterated over, but isn't in :attr:`data` or :meth:`to_json`.

    :ivar account: The user's account.
    :ivar user_profile: The user's profile in the account.
    :ivar plugins: The plugins.

    .. code-block:: python

        plugins = Plugins(user=user, account=account)
        len(plugins)
        # 12
        [plugin.name for plugin in plugins if plugin.ready]
    """

    account: Optional[Account] = None
    user_profile: Optional[UserProfile] = None
    plugins: list[PluginBase] = []

    def __init__(self, user: User, account: Account):
        """
        Load the plugins from the database.

        :param user: The user.
        :param account: The user's account, or None for that of the user's default profile.
        """

        self.plugins = []
        self.account = account or UserProfile.get_cached_object(user=user).account
        self.user_profile = UserProfile.get_cached_object(user=user, account=account)

        # plugins for this user profile, followed by those of the smarter admin user profile
        smarter_admin_user_profile = get_cached_smarter_admin_user_profile()
        for user_profile in (self.user_profile, smarter_admin_user_profile):
            for plugin_meta in PluginMeta.objects.filter(user_profile=user_profile):
                plugin = self.load_plugin(plugin_meta=plugin_meta, user_profile=user_profile)
                if plugin is not None:
                    self.plugins.append(plugin)

    def __len__(self) -> int:
        """Return the number of loaded plugins, ready or not."""
        return len(self.plugins)

    def __iter__(self) -> Iterator[PluginBase]:
        """Iterate over the loaded plugins, ready or not."""
        return iter(self.plugins)

    def __repr__(self) -> str:
        """Return the user's profile, and the number of plugins."""
        return f"<{self.__class__.__name__} user_profile={self.user_profile} count={len(self)}>"

    @staticmethod
    def load_plugin(plugin_meta: PluginMeta, user_profile: UserProfile) -> Optional[PluginBase]:
        """
        Load a plugin, or log and skip it if it cannot be loaded.

        One malformed plugin, for example one whose plugin data is missing,
        should not prevent the others from being listed.

        :param plugin_meta: The plugin's PluginMeta.
        :param user_profile: The plugin's owner.
        :returns: The plugin, or None if it cannot be loaded.
        """
        try:
            plugin_controller = PluginController(
                user_profile=user_profile,
                plugin_meta=plugin_meta,
            )
            if not plugin_controller or not plugin_controller.plugin:
                raise PluginDataValueError(
                    f"PluginController could not be created for plugin_id: {plugin_meta.id}, user_profile: {user_profile}"  # type: ignore[arg-type]
                )
            return plugin_controller.plugin
        # pylint: disable=W0718
        except Exception as e:
            logger.warning(
                "skipping plugin %s (id: %s) for %s, which cannot be loaded: %s",
                plugin_meta.name,
                plugin_meta.id,  # type: ignore[reportAttributeAccessIssue]
                user_profile,
                e,
            )
            return None

    @property
    def data(self) -> list[SmarterDictType]:
        """Return each ready plugin's manifest, as a dictionary."""
        retval: list[SmarterDictType] = []
        for plugin in self.plugins:
            plugin_data = plugin.data if plugin.ready else None
            if plugin_data is not None:
                retval.append(plugin_data)
        return retval

    def to_json(self) -> list[SmarterDictType]:
        """
        Return each ready plugin's manifest, as JSON-compatible data.

        :returns: The manifests.
        """
        retval: list[SmarterDictType] = []
        for plugin in self.plugins:
            plugin_json = plugin.to_json() if plugin.ready else None
            if plugin_json is not None:
                retval.append(plugin_json)
        return retval
