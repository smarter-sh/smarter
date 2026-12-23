"""The prompt's toolkits, in the order in which they are asked whether they own one of the LLM's function calls."""

from typing import Optional

from smarter.apps.backoffice.llmtool.actions.toolkit import ActionToolkit
from smarter.apps.backoffice.llmtool.agents.toolkit import AgentToolkit
from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.llmtool.media.toolkit import MediaToolkit
from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import Toolkit
from smarter.apps.backoffice.mcpclient.toolkit import MCPToolkit
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiToolConfirmation,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.guardrails import (
    GuardrailsMixin,
)
from smarter.apps.backoffice.vectorsearch.toolkit import VectorsearchToolkit
from smarter.apps.backoffice.visitor.memories import MemoryToolkit
from smarter.apps.frontoffice.interview.llm.cart import CartToolkit


class ToolkitRegistryMixin(GuardrailsMixin):
    """
    Hold the prompt's toolkits, and name the tools that they own.

    It builds on :class:`~.guardrails.GuardrailsMixin`, whose definition Guardrails screen what MCP servers say about
    their tools.
    """

    mcp_toolkit: Optional[MCPToolkit] = None
    """The MCP tools of the current prompt.

    See :meth:`~.mcp.MCPToolsMixin.handle_mcp_clients`.
    """

    extension_toolkit: Optional[ExtensionToolkit] = None
    """The extension tools of the current prompt.

    See :meth:`~.extensions.ExtensionToolsMixin.handle_extensions`.
    """

    vectorsearch_toolkit: Optional[VectorsearchToolkit] = None
    """The Vectorsearch tools of the current prompt.

    See :meth:`~.vectorsearches.VectorsearchToolsMixin.handle_vectorsearches`.
    """

    cart_toolkit: Optional[CartToolkit] = None
    """The cart tools of an order Interview's cart step, while it waits for the person to check out.

    The Interview sets it (see :meth:`~.interview.interviews.InterviewsMixin.start_cart_turn`), and :meth:`~.cart.CartToolsMixin.handle_cart` offers
    its tools.
    """

    memory_toolkit: Optional[MemoryToolkit] = None
    """The memory tools of the current prompt, for a visitor whom the LLMClient remembers.

    See :meth:`~.memories.MemoryToolsMixin.handle_memories`.
    """

    action_toolkit: Optional[ActionToolkit] = None
    """The action tools of the current prompt, which the LLMClient's ``spec.config.actions`` sets up.

    See :meth:`~.actions.ActionToolsMixin.handle_actions`.
    """

    media_toolkit: Optional[MediaToolkit] = None
    """The media tools of the current prompt, which the LLMClient's ``spec.config.media`` sets up.

    See :meth:`~.media.MediaToolsMixin.handle_media`.
    """

    agent_toolkit: Optional[AgentToolkit] = None
    """The agent tools of the current prompt, which ask the LLMClients that its ``spec.config.agents`` lists.

    See :meth:`~.agents.AgentToolsMixin.handle_agents`.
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
        Return the prompt's toolkits: its Extensions', MCP servers', Vectorsearches', cart's, memory's, actions', media's, agents' and plugins'.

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
            self.action_toolkit,
            self.media_toolkit,
            self.agent_toolkit,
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


__all__ = ["ToolkitRegistryMixin"]
