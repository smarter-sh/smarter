"""Offer the LLM the tool of each of the LLMClient's plugins that its selection rules pick for the prompt."""

from smarter.apps.backoffice.llmtool.models import PluginPrompt
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.common.exceptions import (
    SmarterValueError,
)
from smarter.lib import logging

from .registry import (
    ToolkitRegistryMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class PluginToolsMixin(ToolkitRegistryMixin):
    """Offer the LLM the tools of the LLMClient's selected plugins."""

    def handle_plugin_selected(self, plugin: PluginBase) -> None:
        """
        Handle a plugin being selected.

        does the prompt have anything to do with any of the search terms defined in a plugin?
        The LLMClient's model, temperature and max_completion_tokens are used whichever plugins
        are selected: a plugin customizes the prompt's messages and tools, not the LLM settings.
        2025-10-02: updated to validate that messages and tools are lists.
        2025-10-02: updated to use plugin.plugin_meta.name for the plugin name.

        :param plugin: The plugin instance that was selected.
        :type plugin: PluginBase

        :returns: None
        :rtype: None
        """
        logger.debug("called.")
        if not isinstance(self.messages, list):
            raise SmarterValueError(f"{self.formatted_class_name}: messages must be a list, got {type(self.messages)}")
        if not isinstance(plugin.plugin_prompt, PluginPrompt):
            raise SmarterValueError(
                f"{self.formatted_class_name}: plugin_prompt must be an instance of PluginPrompt, got {type(plugin.plugin_prompt)}"
            )
        self.messages = plugin.customize_prompt(self.messages)
        if self.tools is None:
            self.tools = []
        self.tools.append(plugin.custom_tool)
        self.available_functions[plugin.function_calling_identifier] = plugin.tool_call_fetch_plugin_response
        if plugin.plugin_meta is None:
            raise SmarterValueError(f"{self.formatted_class_name}: plugin_meta is required, but was not set.")
        self.append_message_plugin_selected(plugin=plugin.plugin_meta.name)
        llm_tool_presented.send(sender=self.handle_plugin_selected, tool=plugin.custom_tool, plugin=plugin)
        # note to self: Plugin sends a plugin_selected signal, so no need to send it here.


__all__ = ["PluginToolsMixin"]
