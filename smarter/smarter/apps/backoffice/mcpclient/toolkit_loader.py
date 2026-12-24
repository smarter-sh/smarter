"""
Load the tools of an LLMClient's MCP servers for a prompt, and add their instructions to its system prompt.

The tools whose definitions changed since they were approved, or that a definition Guardrail blocked, are left out,
and the person is told why. :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import MCPClient
from .toolkit import (
    MCP_INSTRUCTIONS_PREFIX,
    MCPToolkit,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


def load_toolkit(host: ToolkitHost) -> Optional[MCPToolkit]:
    """
    Load the tools of the prompt's LLMClient's MCP servers.

    The LLMClient's active MCPClients, listed in its manifest's ``spec.mcpClients``, are loaded into an
    :class:`~smarter.apps.backoffice.mcpclient.toolkit.MCPToolkit`, and their servers' instructions are added to the
    system prompt. An MCP server that can't be reached is skipped, and reported in the chat, as are the tools whose
    changed definitions await approval (see :mod:`smarter.apps.backoffice.mcpclient.pins`), and those whose
    definitions a definition Guardrail blocked (see :mod:`smarter.apps.backoffice.mcpclient.screening`).

    :param host: The prompt's harness.
    :returns: The toolkit, or None for a prompt whose LLMClient has no active MCPClients.
    """
    # imported here: the LLMClient models import the plugins, which import the harness's packages.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClientMCPClients

    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    mcpclients = LLMClientMCPClients.mcpclients_for(prompt.llmclient)
    if not mcpclients:
        return None
    logger.debug("loading MCPClients: %s", [mcpclient.name for mcpclient in mcpclients])
    toolkit = screened_toolkit(host, mcpclients)
    host.replace_system_instructions(MCP_INSTRUCTIONS_PREFIX, toolkit.system_prompt())
    if toolkit.connected:
        names = ", ".join(mcpclient.name for mcpclient in toolkit.connected)
        host.append_note(f"Smarter added the tools of these MCP servers: {names}")
    for name, error in toolkit.errors.items():
        host.append_error(f"Smarter could not use the {name} MCP server: {error}")
    report_withheld_tools(host, toolkit)
    return toolkit


def screened_toolkit(host: ToolkitHost, mcpclients: list[MCPClient]) -> MCPToolkit:
    """
    Load the MCP tools of the prompt, screened by the LLMClient's definition Guardrails, if it has any.

    The Guardrails' LLM calls, e.g. an LLM judge's, are charged as the other stages' are: see
    :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.guardrails.GuardrailsMixin.charged_guardrail_calls`.

    :param host: The prompt's harness.
    :param mcpclients: The LLMClient's active MCPClients.
    :returns: The loaded toolkit.
    """
    pipeline = host.guardrail_pipeline
    toolkit = MCPToolkit(mcpclients, guardrails=pipeline)
    if pipeline is None:
        return toolkit.load()
    llmclient_locator = ""
    if pipeline.llmclient is not None:
        llmclient_locator = pipeline.llmclient.record_locator
    with host.charged_guardrail_calls(llmclient_locator):
        toolkit.load()
    return toolkit


def report_withheld_tools(host: ToolkitHost, toolkit: MCPToolkit) -> None:
    """
    Tell the person which MCP tools Smarter left out because their definitions changed, or a Guardrail blocked them.

    Each MCP server whose changed tools, or instructions, await the MCPClient's owner's approval gets one message (see
    :mod:`smarter.apps.backoffice.mcpclient.pins`), and each whose definitions a definition Guardrail blocked gets
    another (see :mod:`smarter.apps.backoffice.mcpclient.screening`).

    :param host: The prompt's harness.
    :param toolkit: The loaded toolkit.
    """
    for name, withheld in toolkit.withheld.items():
        host.append_error(
            f"The {name} MCP server changed what it says about {', '.join(withheld)}, so Smarter left them "
            "out until the MCPClient's owner approves the change."
        )
    for name, blocked in toolkit.blocked.items():
        host.append_error(
            f"A guardrail blocked what the {name} MCP server says about {', '.join(blocked)}, so Smarter left "
            "them out."
        )


__all__ = ["load_toolkit"]
