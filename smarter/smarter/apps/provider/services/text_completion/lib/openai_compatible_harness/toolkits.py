"""Offer the LLM the tools of an LLMClient's plugins, MCP servers, extensions and Vectorsearches."""

from typing import Optional

from smarter.apps.account.models import (
    UserProfile,
)
from smarter.apps.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.llmtool.models import PluginMeta, PluginPrompt
from smarter.apps.llmtool.plugin.base import PluginBase
from smarter.apps.mcpclient.toolkit import MCP_INSTRUCTIONS_PREFIX, MCPToolkit
from smarter.apps.prompt.models import Prompt
from smarter.apps.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.provider.services.text_completion.const import OpenAIMessageKeys
from smarter.apps.provider.services.text_completion.lib.chat_provider_base import (
    SmarterChatProviderBase,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    should_log,
)
from smarter.apps.vectorsearch.toolkit import VectorsearchToolkit
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterValueError,
)
from smarter.lib import logging
from smarter.lib.logging import WaffleSwitchedLoggerWrapper

base_logger = logging.getSmarterLogger(__name__)
logger = WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ToolkitsMixin(SmarterChatProviderBase):
    """
    Add the tools of the LLMClient's plugins, MCP servers, extensions and Vectorsearches to a prompt's request.

    Each kind of tool is loaded into its toolkit, whose tools are offered to the LLM, and whose
    functions answer the LLM's tool calls. See :class:`ToolCallsMixin`.
    """

    mcp_toolkit: Optional[MCPToolkit] = None
    """The MCP tools of the current prompt.

    See :meth:`handle_mcp_clients`.
    """

    extension_toolkit: Optional[ExtensionToolkit] = None
    """The extension tools of the current prompt.

    See :meth:`handle_extensions`.
    """

    vectorsearch_toolkit: Optional[VectorsearchToolkit] = None
    """The Vectorsearch tools of the current prompt.

    See :meth:`handle_vectorsearches`.
    """

    def tool_display_name(self, function_name: str) -> str:
        """
        Return the human-readable name of a tool call's function, for progress messages.

        A plugin's function name is symbolic, e.g. ``smarter_plugin_0000000016``, so its
        PluginMeta's name is returned instead. An MCP function's name is prefixed with its
        server's number, so the MCP tool's own name is returned instead, and likewise an
        extension tool's name is returned without its ``ext_<slug>_`` prefix, and a Vectorsearch tool's
        Vectorsearch's name instead of ``smarter_vectorsearch_<id>``. Anything else,
        e.g. a plugin that can't be found, is returned as is.

        :param function_name: The function name that the LLM called.
        :type function_name: str
        :returns: The tool's name, as users know it.
        :rtype: str
        """
        if self.mcp_toolkit is not None and self.mcp_toolkit.is_mcp_function(function_name):
            function = self.mcp_toolkit.functions.get(function_name)
            return getattr(function, "tool_name", None) or function_name
        if self.extension_toolkit is not None and self.extension_toolkit.is_extension_function(function_name):
            return self.extension_toolkit.tool_name_for(function_name) or function_name
        if self.vectorsearch_toolkit is not None and self.vectorsearch_toolkit.is_vectorsearch_function(function_name):
            vectorsearch = self.vectorsearch_toolkit.vectorsearch_for(function_name)
            return vectorsearch.name if vectorsearch is not None else function_name
        if function_name.startswith(smarter_settings.function_calling_identifier_prefix):
            try:
                plugin_meta = PluginMeta.get_cached_object(pk=int(function_name.rsplit("_", 1)[-1]))
            except (PluginMeta.DoesNotExist, ValueError):
                return function_name
            return (plugin_meta.name if plugin_meta else None) or function_name
        return function_name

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

    def handle_mcp_clients(self) -> None:
        """
        Offer the LLM the tools of the LLMClient's MCP servers.

        The LLMClient's active MCPClients, listed in its manifest's ``spec.mcpClients``, are
        loaded into an :class:`~smarter.apps.mcpclient.toolkit.MCPToolkit`, whose tools are
        added to the request, and whose servers' instructions are added to the system prompt.
        An MCP server that cannot be reached is skipped, and reported in a Smarter message.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.llmclient.models import LLMClientMCPClients

        self.mcp_toolkit = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None:
            return
        mcpclients = LLMClientMCPClients.mcpclients_for(llmclient)
        if not mcpclients:
            return
        logger.debug(
            "loading MCPClients: %s",
            [mcpclient.name for mcpclient in mcpclients],
        )
        self.mcp_toolkit = MCPToolkit(mcpclients).load()
        if self.mcp_toolkit.tools:
            if self.tools is None:
                self.tools = []
            if self.available_functions is None:
                self.available_functions = {}
            self.tools.extend(self.mcp_toolkit.tools)
            for function_name in self.mcp_toolkit.functions:
                self.available_functions[function_name] = self.mcp_toolkit.call
        instructions = self.mcp_toolkit.system_prompt()
        if instructions and isinstance(self.messages, list):
            for i, message in enumerate(self.messages):
                if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                    content = message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY) or ""
                    # the persisted thread keeps the system message that an earlier prompt
                    # extended, so its instructions are replaced, never added again.
                    content = content.split(MCP_INSTRUCTIONS_PREFIX, 1)[0].rstrip()
                    self.messages[i] = {
                        **message,
                        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: (
                            f"{content}\n\n{instructions}" if content else instructions
                        ),
                    }
                    break
            else:
                self.messages.insert(
                    0,
                    {
                        OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
                        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: instructions,
                    },
                )
        if self.mcp_toolkit.connected:
            names = ", ".join(mcpclient.name for mcpclient in self.mcp_toolkit.connected)
            self.append_message(
                role=OpenAIMessageKeys.SMARTER_MESSAGE_KEY,
                content=f"Smarter added the tools of these MCP servers: {names}",
            )
        for name, error in self.mcp_toolkit.errors.items():
            self.append_message(
                role=OpenAIMessageKeys.SMARTER_ERROR_KEY,
                content=f"Smarter could not use the {name} MCP server: {error}",
            )

    def handle_extensions(self) -> None:
        """
        Offer the LLM the tools of the LLMClient's extensions.

        The LLMClient's extensions, listed in its manifest's ``spec.extensions``, are loaded
        into an :class:`~smarter.apps.llmtool.extension.toolkit.ExtensionToolkit`, whose
        tools are added to the request. An extension that is disabled, not available to the
        LLMClient's account, or whose code does not load, is skipped, and reported in a
        Smarter message.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.llmclient.models import LLMClientExtensions

        self.extension_toolkit = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None:
            return
        extensions = LLMClientExtensions.extensions_for(llmclient)
        if not extensions:
            return
        logger.debug(
            "loading extensions: %s",
            [extension.slug for extension in extensions],
        )
        self.extension_toolkit = ExtensionToolkit(
            extensions,
            account=getattr(llmclient.user_profile, "account", None),
            user_profile=self.user_profile if isinstance(self.user_profile, UserProfile) else None,
            llmclient=llmclient,
        ).load()
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in self.extension_toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = self.extension_toolkit.call
            llm_tool_presented.send(sender=self.handle_extensions, tool=tool, plugin=None)
        if self.extension_toolkit.loaded:
            names = ", ".join(extension.slug for extension in self.extension_toolkit.loaded)
            self.append_message(
                role=OpenAIMessageKeys.SMARTER_MESSAGE_KEY,
                content=f"Smarter added the tools of these extensions: {names}",
            )
        for slug, error in self.extension_toolkit.errors.items():
            self.append_message(
                role=OpenAIMessageKeys.SMARTER_ERROR_KEY,
                content=f"Smarter could not use the {slug} extension: {error}",
            )

    def handle_vectorsearches(self) -> None:
        """
        Offer the LLM a search tool for each of the LLMClient's Vectorsearches.

        The LLMClient's enabled Vectorsearches, listed in its manifest's ``spec.vectorsearches``, are
        loaded into a :class:`~smarter.apps.vectorsearch.toolkit.VectorsearchToolkit`, whose tools,
        one per Vectorsearch, are added to the request. The LLM calls one with a search query, and
        answers from the passages that the search returns.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.llmclient.models import LLMClientVectorsearches

        self.vectorsearch_toolkit = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None:
            return
        vectorsearches = LLMClientVectorsearches.vectorsearches_for(llmclient)
        if not vectorsearches:
            return
        logger.debug(
            "loading vectorsearches: %s",
            [vectorsearch.name for vectorsearch in vectorsearches],
        )
        self.vectorsearch_toolkit = VectorsearchToolkit(vectorsearches)
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in self.vectorsearch_toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = self.vectorsearch_toolkit.call
            llm_tool_presented.send(sender=self.handle_vectorsearches, tool=tool, plugin=None)
        names = ", ".join(vectorsearch.name for vectorsearch in vectorsearches)
        self.append_message(
            role=OpenAIMessageKeys.SMARTER_MESSAGE_KEY,
            content=f"Smarter added a search tool for these vectorsearches: {names}",
        )
