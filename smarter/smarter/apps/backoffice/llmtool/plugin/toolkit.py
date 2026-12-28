"""
The toolkit of an LLMClient's plugins, which answers the LLM's calls of a plugin's function.

A plugin's function is named after the plugin's id, e.g. ``smarter_plugin_0000000016`` for the plugin whose
PluginMeta's id is 16, so this toolkit finds the plugin from the name alone, when the LLM calls it. Which plugins
the LLM is offered, and when, is the harness's choice (each plugin's selector decides). See
:class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit` for the questions that every toolkit answers.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models import UserProfile
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.typing import SmarterDictType

from .base import PluginBase


class PluginToolkit(AccountMixin):
    """
    Answer the LLM's calls of plugins' functions, for one prompt.

    The toolkit is an :class:`~smarter.apps.core.account.mixins.account.AccountMixin`: give it the LLMClient owner's
    ``user_profile``, for whom a plugin is loaded, and AccountMixin sets its ``account`` and ``user`` from it, so the
    three always agree, and refuses to change any of them once they are set.

    :param args: Passed to AccountMixin.
    :param kwargs: Passed to AccountMixin, e.g. ``user_profile``.

    **Example usage**::

        toolkit = PluginToolkit(user_profile=user_profile)
        if toolkit.owns("smarter_plugin_0000000016"):
            result = toolkit.answer("smarter_plugin_0000000016", {"city": "Vancouver"})
    """

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return no tools: the harness offers each plugin's tool itself, once the plugin's selector picks it.

        :returns: An empty list.
        """
        return []

    def plugin_meta_for(self, function_name: str) -> Optional[PluginMeta]:
        """
        Return the PluginMeta of a plugin's function.

        :param function_name: A plugin's function, which ends with ``_<plugin id>``.
        :returns: The PluginMeta, or None if the name ends with no id, or with the id of no plugin.
        """
        # rsplit("_", 1) splits the function's name at its last underscore only, and [-1] is the part
        # after it, the plugin's id, e.g. 0000000016 in smarter_plugin_0000000016.
        plugin_id_text = function_name.rsplit("_", 1)[-1]
        try:
            plugin_id = int(plugin_id_text)
        except ValueError:
            return None
        try:
            plugin_meta = PluginMeta.get_cached_object(pk=plugin_id)
        except PluginMeta.DoesNotExist:
            return None
        return plugin_meta

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is a plugin's.

        The name of a plugin's function starts with the platform's plugin prefix, e.g. ``smarter_plugin``.

        :param function_name: The function that the LLM called.
        :returns: True for a plugin's function.
        """
        return function_name.startswith(smarter_settings.function_calling_identifier_prefix)

    def display_name(self, function_name: str) -> str:
        """
        Return the plugin's name, in place of its symbolic function name.

        :param function_name: The function that the LLM called.
        :returns: The plugin's name, or the function's name if the plugin can't be found.
        """
        plugin_meta = self.plugin_meta_for(function_name)
        if plugin_meta is None or not plugin_meta.name:
            return function_name
        return plugin_meta.name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the name of the plugin that offers a function.

        :param function_name: The function that the LLM called.
        :returns: The plugin's name, or None if the plugin can't be found.
        """
        plugin_meta = self.plugin_meta_for(function_name)
        if plugin_meta is None:
            return None
        return plugin_meta.name

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call before it runs: nobody, for a plugin's.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return the record locator of the plugin whose budget must allow a call of its function.

        :param function_name: The function that the LLM called.
        :returns: The PluginMeta's record locator, or None if the plugin can't be found.
        """
        plugin_meta = self.plugin_meta_for(function_name)
        if plugin_meta is None:
            return None
        return plugin_meta.record_locator

    def plugin_for(self, function_name: str) -> PluginBase:
        """
        Return the plugin whose function the LLM called, loaded for the prompt's user.

        :param function_name: The function that the LLM called.
        :returns: The plugin.
        :raises SmarterConfigurationError: If the plugin does not exist or cannot be loaded, or the toolkit has no
            user profile.
        """
        plugin_meta = self.plugin_meta_for(function_name)
        if plugin_meta is None:
            raise SmarterConfigurationError(f"plugin of the function {function_name} not found. This is a bug.")
        user_profile = self.user_profile
        if not isinstance(user_profile, UserProfile):
            raise SmarterConfigurationError("user_profile is required to handle plugin calls.")
        plugin_controller = PluginController(user_profile=user_profile, plugin_meta=plugin_meta)
        if not plugin_controller or not plugin_controller.plugin:
            raise SmarterConfigurationError(f"plugin of the function {function_name} not found or not initialized.")
        return plugin_controller.plugin

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a plugin's call, and name the plugin, which the harness charges and records as a plugin call.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The plugin's response, the plugin, and its PluginMeta for the record.
        :raises SmarterConfigurationError: See :meth:`plugin_for`.
        """
        plugin = self.plugin_for(function_name)
        plugin.params = arguments
        output = plugin.tool_call_fetch_plugin_response(arguments)
        result = ToolCallAnswer(output=output, plugin=plugin)
        result.record[_InternalKeys.SMARTER_PLUGIN_KEY] = PluginMetaSerializer(plugin.plugin_meta).data
        return result

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return whether a plugin's response may be cached: a plugin's remote calls are, unless it sends anything but GET.

        A plugin whose answers belong to one chat session (``answer_is_cacheable``), e.g. a FileLibraryPlugin, is not.
        Neither is an SqlPlugin's on a database that an app can change (``PluginDataSql.cacheable``).

        :param function_name: The function that the LLM called.
        :param result: The call's result, which names the plugin.
        :returns: True for a cacheable response.
        """
        plugin = result.plugin
        if plugin is None:
            return False
        if not plugin.answer_is_cacheable:
            return False
        if not getattr(plugin.plugin_data, "cacheable", True):
            return False
        method = getattr(plugin.plugin_data, "method", None)
        if not method:
            return True
        is_get = str(method).upper() == "GET"
        return is_get


__all__ = ["PluginToolkit"]
