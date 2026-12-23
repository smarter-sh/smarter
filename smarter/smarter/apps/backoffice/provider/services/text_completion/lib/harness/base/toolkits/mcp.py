"""
Offer the LLM the tools of the LLMClient's MCP servers, and add their instructions to the system prompt.

The tools whose definitions changed since they were approved, or that a definition Guardrail blocked, are left out,
and the person is told why.
"""

from typing import Optional

from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.toolkit import (
    MCP_INSTRUCTIONS_PREFIX,
    MCPToolkit,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    with_content,
)
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, system_message

from .plugins import (
    PluginToolsMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class MCPToolsMixin(PluginToolsMixin):
    """Offer the LLM the tools of the LLMClient's MCP servers."""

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


__all__ = ["MCPToolsMixin"]
