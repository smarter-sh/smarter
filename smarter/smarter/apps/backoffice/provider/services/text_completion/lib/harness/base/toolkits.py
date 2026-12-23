"""
Choose the tools that a prompt offers the LLM, and keep them in toolkits that answer the LLM's tool calls.

An LLMClient reaches data and services through tools: its plugins, MCP servers, Extensions and Vectorsearches. Smarter
adds its own, when they apply: the cart of an order Interview, and the memory tools with which the LLM remembers facts
about a visitor. :class:`ToolkitsMixin` loads each kind into a toolkit, which holds the tools' definitions, offered in
the request, and the functions that run them. When the LLM calls a tool, :mod:`.tool_calls` asks the toolkits which
one owns it.

Some tools are left out, and the person is told why: an MCP tool whose definition changed since it was approved, or
that a definition guardrail blocked, and the tools that need to know who the person is, in an anonymous session. The
MCP servers' instructions are added to the system prompt.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.end_user import current_end_user
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.models import PluginPrompt
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import Toolkit
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.toolkit import (
    MCP_INSTRUCTIONS_PREFIX,
    MCPToolkit,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiToolConfirmation,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    tool_results_since_user,
    with_content,
)
from smarter.apps.backoffice.vectorsearch.toolkit import VectorsearchToolkit
from smarter.apps.backoffice.visitor.memories import (
    REMEMBER,
    MemoryToolkit,
    current_visitor_memories,
)
from smarter.apps.core.account.models import (
    UserProfile,
)
from smarter.apps.frontoffice.interview.llm.cart import CartToolkit
from smarter.common.exceptions import (
    SmarterValueError,
)
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, system_message
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS
from smarter.lib.typing import required

from .const import (
    should_log,
)
from .guardrails import (
    GuardrailsMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ToolkitsMixin(GuardrailsMixin):
    """
    Add the tools of the LLMClient's plugins, MCP servers, extensions and Vectorsearches to a prompt's request.

    Each kind of tool is loaded into its toolkit, whose tools are offered to the LLM, and whose
    functions answer the LLM's tool calls. See :class:`ToolCallsMixin`. It builds on
    :class:`~.guardrails.GuardrailsMixin`, whose definition Guardrails screen what MCP servers say about their tools.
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

    cart_toolkit: Optional[CartToolkit] = None
    """The cart tools of an order Interview's cart step, while it waits for the person to check out.

    The Interview sets it (see :meth:`~.interview.interviews.InterviewsMixin.start_cart_turn`), and :meth:`handle_cart` offers
    its tools.
    """

    memory_toolkit: Optional[MemoryToolkit] = None
    """The memory tools of the current prompt, for a visitor whom the LLMClient remembers.

    See :meth:`handle_memories`.
    """

    plugin_toolkit: Optional[PluginToolkit] = None
    """The toolkit of the LLMClient's plugins, built the first time that it's needed.

    See :meth:`toolkits`.
    """

    confirmation: Optional[PromptChatApiToolConfirmation] = None
    """The MCP tool call that the current prompt paused for, until the user allows or denies it.

    See :class:`~.confirmations.ConfirmationsMixin`.
    """

    content_choice: Optional[PromptChatApiContentChoice] = None
    """The question that the current prompt paused for, until the user answers or skips it.

    See :class:`~.content_choices.ContentChoicesMixin`.
    """

    def toolkits(self) -> list[Optional[Toolkit]]:
        """
        Return the prompt's toolkits: its Extensions', MCP servers', Vectorsearches', cart's, memory's and plugins'.

        A plugin's toolkit comes last, since it owns every function whose name has the plugin prefix.

        :returns: The toolkits, of which those that the prompt doesn't have are None.
        """
        plugin_toolkit = self.plugin_toolkit
        if plugin_toolkit is None:
            plugin_toolkit = PluginToolkit(user_profile=self.user_profile)
            if self.user_profile is not None:
                # the owner is set for the rest of the prompt, so its plugins' toolkit is built once.
                self.plugin_toolkit = plugin_toolkit
        toolkits: list[Optional[Toolkit]] = [
            self.extension_toolkit,
            self.mcp_toolkit,
            self.vectorsearch_toolkit,
            self.cart_toolkit,
            self.memory_toolkit,
            plugin_toolkit,
        ]
        return toolkits

    def tool_display_name(self, function_name: str) -> str:
        """
        Return the human-readable name of a tool call's function, for progress messages.

        A plugin's function name is symbolic, e.g. ``smarter_plugin_0000000016``, so its
        PluginMeta's name is returned instead. An MCP function's name is prefixed with its
        server's number, so the MCP tool's own name is returned instead, and likewise an
        extension tool's name is returned without its ``ext_<slug>_`` prefix, and a Vectorsearch tool's
        Vectorsearch's name instead of ``smarter_vectorsearch_<id>``. Each toolkit decides
        (see :meth:`~.base.tools.ToolCallDispatcher.display_name`). Anything else,
        e.g. a plugin that can't be found, is returned as is.

        :param function_name: The function name that the LLM called.
        :type function_name: str
        :returns: The tool's name, as users know it.
        :rtype: str
        """
        dispatcher = self.tool_dispatcher()
        return dispatcher.display_name(function_name)

    def offer_resource_tools(self, input_text: str) -> None:
        """
        Offer the LLM the tools of the LLMClient's resources: its plugins, MCP servers, extensions and Vectorsearches.

        :param input_text: The text that the plugins are selected by, e.g. the user's message.
        """
        # add plugins to the prompt if any are selected
        if self.plugins:
            user_profile = required(self.user_profile, "user_profile")
            for plugin in self.plugins:
                if plugin.uses_end_user and current_end_user() is None:
                    # see report_signed_in_only_tools().
                    continue
                if plugin.selected(user=user_profile.user, input_text=input_text, messages=self.messages):
                    self.handle_plugin_selected(plugin=plugin)

        # add the tools and instructions of the llmclient's MCP servers
        self.handle_mcp_clients()

        # add the tools of the llmclient's extensions
        self.handle_extensions()

        # add a search tool for each of the llmclient's vectorsearches
        self.handle_vectorsearches()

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
        loaded into an :class:`~smarter.apps.backoffice.mcpclient.toolkit.MCPToolkit`, whose tools are
        added to the request, and whose servers' instructions are added to the system prompt.
        An MCP server that cannot be reached is skipped, and reported in a Smarter message, as are
        the tools whose changed definitions await approval (see :mod:`smarter.apps.backoffice.mcpclient.pins`),
        and those whose definitions a definition Guardrail blocked (see :mod:`smarter.apps.backoffice.mcpclient.screening`).

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientMCPClients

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
        self.mcp_toolkit = self.load_mcp_toolkit(mcpclients)
        if self.mcp_toolkit.tools:
            if self.tools is None:
                self.tools = []
            if self.available_functions is None:
                self.available_functions = {}
            self.tools.extend(self.mcp_toolkit.tools)
            for function_name in self.mcp_toolkit.functions:
                self.available_functions[function_name] = self.mcp_toolkit.call
        self.add_mcp_instructions(self.mcp_toolkit.system_prompt())
        if self.mcp_toolkit.connected:
            names = ", ".join(mcpclient.name for mcpclient in self.mcp_toolkit.connected)
            self.append_note(
                f"Smarter added the tools of these MCP servers: {names}",
            )
        for name, error in self.mcp_toolkit.errors.items():
            self.append_error(
                f"Smarter could not use the {name} MCP server: {error}",
            )
        self.report_withheld_mcp_tools()

    def load_mcp_toolkit(self, mcpclients: list[MCPClient]) -> MCPToolkit:
        """
        Load the MCP tools of the prompt, screened by the LLMClient's definition Guardrails, if it has any.

        The Guardrails' LLM calls, e.g. an LLM judge's, are charged as the other stages' are: see
        :meth:`~.guardrails.GuardrailsMixin.charged_guardrail_calls`.

        :param mcpclients: The LLMClient's active MCPClients.
        :returns: The loaded toolkit.
        """
        pipeline = self.guardrail_pipeline
        toolkit = MCPToolkit(mcpclients, guardrails=pipeline)
        if pipeline is None:
            return toolkit.load()
        llmclient_locator = ""
        if pipeline.llmclient is not None:
            llmclient_locator = pipeline.llmclient.record_locator
        with self.charged_guardrail_calls(llmclient_locator):
            toolkit.load()
        return toolkit

    def add_mcp_instructions(self, instructions: Optional[str]) -> None:
        """
        Add the MCP servers' instructions to the system prompt, or start the thread with them.

        The persisted thread keeps the system message that an earlier prompt extended, so its
        instructions are replaced, never added again.

        :param instructions: The MCP servers' instructions, if they have any.
        """
        if not instructions or not isinstance(self.messages, list):
            return
        for i, message in enumerate(self.messages):
            if role_of(message) != OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                continue
            content = content_text(content_of(message))
            content = content.split(MCP_INSTRUCTIONS_PREFIX, 1)[0].rstrip()
            if content:
                content = f"{content}\n\n{instructions}"
            else:
                content = instructions
            self.messages[i] = with_content(message, content)
            return
        self.messages.insert(0, system_message(instructions))

    def report_withheld_mcp_tools(self) -> None:
        """
        Tell the user which MCP tools Smarter left out because their definitions changed, or a Guardrail blocked them.

        Each MCP server whose changed tools, or instructions, await the MCPClient's owner's
        approval gets one message (see :mod:`smarter.apps.backoffice.mcpclient.pins`), and each whose
        definitions a definition Guardrail blocked gets another (see :mod:`smarter.apps.backoffice.mcpclient.screening`).
        """
        if self.mcp_toolkit is None:
            return
        for name, withheld in self.mcp_toolkit.withheld.items():
            self.append_error(
                (
                    f"The {name} MCP server changed what it says about {', '.join(withheld)}, so Smarter left them "
                    "out until the MCPClient's owner approves the change."
                ),
            )
        for name, blocked in self.mcp_toolkit.blocked.items():
            self.append_error(
                f"A guardrail blocked what the {name} MCP server says about {', '.join(blocked)}, so Smarter left "
                "them out.",
            )

    def report_signed_in_only_tools(self) -> None:
        """
        Say which tools Smarter left out of an anonymous session, because they need to know who the user is.

        The LLM isn't told: the message is for the people who read the chat. See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        if current_end_user() is not None:
            return
        left_out = [str(plugin.name) for plugin in self.plugins or [] if plugin.uses_end_user]
        if self.mcp_toolkit is not None:
            left_out.extend(self.mcp_toolkit.signed_in_only)
        if self.extension_toolkit is not None:
            left_out.extend(self.extension_toolkit.signed_in_only)
        if not left_out:
            return
        names = ", ".join(left_out)
        self.append_note(f"Smarter left out these tools, which need a signed-in user: {names}")

    def handle_extensions(self) -> None:
        """
        Offer the LLM the tools of the LLMClient's extensions.

        The LLMClient's extensions, listed in its manifest's ``spec.extensions``, are loaded
        into an :class:`~smarter.apps.backoffice.llmtool.extension.toolkit.ExtensionToolkit`, whose
        tools are added to the request. An extension that is disabled, not available to the
        LLMClient's account, or whose code does not load, is skipped, and reported in a
        Smarter message.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientExtensions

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
            self.append_note(
                f"Smarter added the tools of these extensions: {names}",
            )
        for slug, error in self.extension_toolkit.errors.items():
            self.append_error(
                f"Smarter could not use the {slug} extension: {error}",
            )

    def handle_cart(self) -> None:
        """
        Offer the LLM the cart's tools, while an order Interview's cart step waits.

        The tools look items up in the order's Catalog, change the person's cart, and check it out: see
        :mod:`smarter.apps.frontoffice.interview.llm.cart`. Smarter answers them itself, so they cost nothing but the LLM's tokens.

        :returns: None
        :rtype: None
        """
        toolkit = self.cart_toolkit
        if toolkit is None:
            return
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = toolkit.call
            llm_tool_presented.send(sender=self.handle_cart, tool=tool, plugin=None)
        self.append_note(f"Smarter added the cart tools of Catalog {toolkit.catalog.name}.")

    def handle_memories(self) -> None:
        """
        Offer the LLM the memory tools, for a visitor whom the LLMClient remembers.

        The LLMClient api view loads the visitor's facts for the prompt (see
        :mod:`smarter.apps.backoffice.visitor.memories`). The tools are left out while personalization is paused, e.g.
        during an Interview, and for a model that can't call tools. Smarter answers them itself, so they cost nothing
        but the LLM's tokens.
        """
        self.memory_toolkit = None
        memories = current_visitor_memories()
        if memories is None:
            return
        if self.personalization_paused():
            return
        if str(self.model) in TOOLS_UNSUPPORTED_MODELS:
            return
        toolkit = MemoryToolkit(memories, screen_fact=self.handle_memory_guardrails)
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = toolkit.call
            llm_tool_presented.send(sender=self.handle_memories, tool=tool, plugin=None)
        self.memory_toolkit = toolkit
        self.withdraw_remember_after_tool_results()

    def withdraw_remember_after_tool_results(self) -> None:
        """
        Withdraw the memory tool that saves a fact, once any other tool's result entered the prompt.

        A tool's result may carry text that is written to steer the LLM, and a fact that it planted would come back in
        every later chat session, so facts are saved only from the person's own messages. A call of the tool after
        this is refused. See :mod:`smarter.apps.backoffice.visitor.memories.toolkit`.
        """
        toolkit = self.memory_toolkit
        if toolkit is None or toolkit.remember_withdrawn:
            return
        if not isinstance(self.messages, list):
            return
        results = tool_results_since_user(self.messages)
        others = [name for name in results if not toolkit.is_memory_function(name)]
        if not others:
            return
        toolkit.withdraw_remember()
        if self.tools is None:
            return
        offered = []
        for tool in self.tools:
            if tool["function"]["name"] != REMEMBER:
                offered.append(tool)
        self.tools = offered

    def handle_vectorsearches(self) -> None:
        """
        Offer the LLM a search tool for each of the LLMClient's Vectorsearches.

        The LLMClient's enabled Vectorsearches, listed in its manifest's ``spec.vectorsearches``, are
        loaded into a :class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`, whose tools,
        one per Vectorsearch, are added to the request. The LLM calls one with a search query, and
        answers from the passages that the search returns.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientVectorsearches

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
        self.append_note(
            f"Smarter added a search tool for these vectorsearches: {names}",
        )
