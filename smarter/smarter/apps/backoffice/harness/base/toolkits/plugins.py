"""
Offer the LLM the tools of the LLMClient's plugins that suit the prompt.

A plugin's manifest has selection rules, e.g. search terms that the person's message must contain, so that a prompt
doesn't carry the tools, and the tokens, of plugins that have nothing to do with it. :class:`~.resources.ToolkitsMixin`
asks each plugin whether it is selected, and passes those that are to :meth:`PluginToolsMixin.handle_plugin_selected`.
"""

from smarter.apps.backoffice.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.harness.signals import llm_tool_presented
from smarter.apps.backoffice.llmtool.models import PluginPrompt
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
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
    """Offers the LLM the tools of the plugins that were selected for the prompt."""

    def handle_plugin_selected(self, plugin: PluginBase) -> None:
        """
        Add a selected plugin to the prompt: its instructions, its tool, and a note that names it.

        The plugin's system prompt is added to the thread's. The model, temperature and maximum tokens remain the
        LLMClient's, whichever plugins are selected.

        :param plugin: The plugin.
        :raises SmarterValueError: If the thread is not a list, or the plugin has no prompt or no metadata.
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
        self.offer_function(plugin.function_calling_identifier, self.plugin_toolkit())
        if plugin.plugin_meta is None:
            raise SmarterValueError(f"{self.formatted_class_name}: plugin_meta is required, but was not set.")
        self.append_message_plugin_selected(plugin=plugin.plugin_meta.name)
        llm_tool_presented.send(sender=self.handle_plugin_selected, tool=plugin.custom_tool, plugin=plugin)
        # note to self: Plugin sends a plugin_selected signal, so no need to send it here.


__all__ = ["PluginToolsMixin"]
