"""
The MCP tools that a prompt offers the LLM.

:class:`MCPToolkit` turns an LLMClient's MCPClients into what an OpenAI-compatible chat
completion needs:

- **tools**: one function tool per MCP server tool that the MCPClient allows, named
  ``mcp<id>_<tool name>``, with the server's description and input schema. If the
  MCPClient allows resources, and the server has any, a ``mcp<id>_read_resource`` tool
  reads them.
- **instructions**: the servers' instructions, for the system prompt.
- **tool calls**: :meth:`MCPToolkit.call` runs a tool call on the right server, and
  returns the result as text for the LLM. Errors are returned to the LLM as text, so
  that it can recover, rather than failing the prompt. The results of read-only tools
  and resource reads are cached for the MCPClient's ``cacheTtl``.

An MCP server that cannot be reached is skipped, and reported in :attr:`MCPToolkit.errors`,
so that one unavailable server does not fail the prompt. A tool, or a server's instructions,
whose definition changed and awaits approval is left out, and reported in
:attr:`MCPToolkit.withheld`. See :mod:`smarter.apps.backoffice.mcpclient.pins`. If the LLMClient has
Guardrails whose stage is ``definition``, they screen each definition that is offered: one that
they block is left out, and reported in :attr:`MCPToolkit.blocked`, and one that they redact is
offered redacted. See :mod:`smarter.apps.backoffice.mcpclient.screening`.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from smarter.apps.backoffice.llmtool.end_user import (
    current_end_user,
    current_end_user_key,
    redact_user_id,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.mcpserver.services import is_staff_endpoint_url
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailStage,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.lib import logging
from smarter.lib.cache.tool_results import cached_tool_call
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .caching import get_cached_catalog
from .connection import (
    MAX_INSTRUCTIONS_CHARACTERS,
    MCPServerConnection,
    MCPToolInfo,
    is_tool_allowed,
    matches_any,
    truncate,
)
from .exceptions import (
    SmarterMCPClientException,
    SmarterMCPClientToolError,
)
from .execution import READ_RESOURCE, TOOL, MCPOperation, result_text, run_mcp_call
from .models import MCPClient
from .pins import (
    ApprovedView,
    approved_view,
    instructions_definition,
    tool_definition,
    tool_definition_json,
)
from .screening import screen_definition, screened_tool
from .signals import (
    mcpclient_resource_read,
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_responded,
)

if TYPE_CHECKING:
    from smarter.apps.backoffice.guardrail.services.pipeline import GuardrailPipeline

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

FUNCTION_NAME_PATTERN = re.compile(r"[^A-Za-z0-9_-]")
"""Every character that the name of an OpenAI function may not have."""

MAX_FUNCTION_NAME_LENGTH = 64
"""The maximum length of an OpenAI function name."""

MCP_INSTRUCTIONS_PREFIX = 'Instructions from the "'
"""How each MCP server's section of the system prompt begins.

See :meth:`MCPToolkit.system_prompt`.
"""
MAX_DESCRIPTION_LENGTH = 1024
"""The maximum length of a tool description offered to the LLM."""
TOOL_CACHE_NAMESPACE = "mcpclient"
"""The namespace of MCP tool results in :func:`~smarter.lib.cache.tool_results.cached_tool_call`."""


@dataclass(frozen=True)
class MCPFunction:
    """
    A function tool that is offered to the LLM, and the MCP tool or resource that a call of it reaches.

    :ivar name: The function's name, from :meth:`MCPToolkit.function_name`.
    :ivar mcpclient: The MCPClient of the server.
    :ivar kind: ``tool``, or ``read_resource`` for the function that reads the server's resources.
    :ivar tool_name: The tool's name, as the server reports it, or None for ``read_resource``.
    """

    name: str
    mcpclient: MCPClient
    kind: str
    tool_name: Optional[str] = None
    read_only: bool = False
    """Whether the call only reads: a resource read, or a tool that the server marks ``readOnlyHint``."""
    confirm: bool = False
    """Whether the user must allow each call before it runs.

    See :func:`needs_confirmation`.
    """
    approve: bool = False
    """Whether an approver of the LLMClient's account must allow each call before it runs.

    See :func:`needs_approval`.
    """
    cacheable: bool = False
    """Whether the call's results may be cached.

    It may if it only reads, and its server is not the staff-only endpoint of this platform's MCPServer,
    whose results depend on who is chatting, and whose every call must reach its audit trail. See
    :func:`~smarter.apps.backoffice.mcpserver.services.acting_user.is_staff_endpoint_url`.
    """


def needs_confirmation(mcpclient: MCPClient, tool: MCPToolInfo) -> bool:
    """
    Return whether the user must allow each call of a tool before it runs.

    The MCPClient's ``require_confirmation`` patterns are the authority. With ``confirm_destructive``, the server's
    hints add the tools that it doesn't mark read-only, or marks destructive. The hints come from the server, which
    may be wrong or hostile, so they can only add a tool, never exempt one that a pattern names.

    :param mcpclient: The MCPClient.
    :param tool: The tool, from the server's catalog.
    :returns: True if the call waits for the user.
    """
    patterns = mcpclient.require_confirmation or []
    if matches_any(tool.name, patterns):
        return True
    if not mcpclient.confirm_destructive:
        return False
    if tool.destructive is True:
        return True
    is_read_only = tool.read_only is True
    return not is_read_only


def needs_approval(mcpclient: MCPClient, tool: MCPToolInfo) -> bool:
    """
    Return whether an approver must allow each call of a tool before it runs.

    The MCPClient's ``require_approval`` patterns decide alone: the server's hints never ask for an approver.

    :param mcpclient: The MCPClient.
    :param tool: The tool, from the server's catalog.
    :returns: True if the call waits for an approver.
    """
    patterns = mcpclient.require_approval or []
    matches = matches_any(tool.name, patterns)
    return matches


def input_schema(tool: MCPToolInfo) -> SmarterDictType:
    """
    Return a tool's input schema as OpenAI function parameters.

    :param tool: The tool.
    :returns: A JSON schema of type object.
    """
    schema = {key: value for key, value in (tool.input_schema or {}).items() if key != "$schema"}
    schema["type"] = "object"
    schema.setdefault("properties", {})
    return schema


class MCPToolkit:
    """
    The MCP tools, instructions and tool call dispatch of one prompt.

    .. code-block:: python

        toolkit = MCPToolkit(LLMClientMCPClients.mcpclients_for(llmclient)).load()
        tools.extend(toolkit.tools)
        ...
        if toolkit.owns(tool_call.function.name):
            content = toolkit.call(tool_call.function.name, arguments)

    :param mcpclients: The LLMClient's active MCPClients, in order of priority.
    :param guardrails: The LLMClient's guardrail pipeline. If it has Guardrails whose stage is ``definition``, they
        screen each definition before it is offered. See :mod:`smarter.apps.backoffice.mcpclient.screening`.
    """

    def __init__(self, mcpclients: list[MCPClient], guardrails: Optional["GuardrailPipeline"] = None):
        self.mcpclients = mcpclients
        self.guardrails: Optional["GuardrailPipeline"] = None
        if guardrails is not None and guardrails.guardrails_for(GuardrailStage.DEFINITION):
            self.guardrails = guardrails
        self.tools: list[SmarterDictType] = []
        self.functions: dict[str, MCPFunction] = {}
        self.instructions: dict[str, str] = {}
        self.errors: dict[str, str] = {}
        self.connected: list[MCPClient] = []
        self.signed_in_only: list[str] = []
        """The names of the MCPClients that were left out because they send the user's id, and the session is anonymous."""
        self.withheld: dict[str, list[str]] = {}
        self.blocked: dict[str, list[str]] = {}
        """The names of the tools, and ``instructions``, whose definitions a definition Guardrail blocked, by server."""

    def function_name(self, mcpclient: MCPClient, name: str) -> str:
        """
        Return a unique OpenAI function name for one of an MCPClient's tools.

        The name is ``mcp<id>_<name>``, with characters that OpenAI does not allow replaced
        by underscores, and at most 64 characters long. If two tools would have the same
        name, a short hash of the tool's name is appended.

        :param mcpclient: The MCPClient.
        :param name: The name of the tool, as the server reports it.
        :returns: The function name.
        """
        sanitized_name = FUNCTION_NAME_PATTERN.sub("_", name)
        candidate = f"mcp{mcpclient.id}_{sanitized_name}"  # type: ignore
        candidate = candidate[:MAX_FUNCTION_NAME_LENGTH]
        if candidate in self.functions:
            suffix = "_" + hashlib.sha256(name.encode()).hexdigest()[:6]
            candidate = candidate[: MAX_FUNCTION_NAME_LENGTH - len(suffix)] + suffix
        return candidate

    def add_function(self, function: MCPFunction, description: str, parameters: SmarterDictType) -> None:
        """
        Add a function tool, and remember what it calls.

        :param function: The MCP tool that the function calls; its ``name`` is the function's name.
        :param description: The tool's description, truncated to ``MAX_DESCRIPTION_LENGTH``.
        :param parameters: The tool's JSON Schema of its parameters.
        """
        self.functions[function.name] = function
        self.tools.append(
            {
                "type": "function",
                "function": {
                    "name": function.name,
                    "description": truncate(description, MAX_DESCRIPTION_LENGTH),
                    "parameters": parameters,
                },
            }
        )

    def load(self) -> "MCPToolkit":
        """
        Fetch each MCPClient's catalog, from the cache if possible, and build its tools.

        :returns: This toolkit.
        """
        for mcpclient in self.mcpclients:
            if mcpclient.send_user_id and current_end_user() is None:
                self.signed_in_only.append(mcpclient.name)
                continue
            try:
                catalog = get_cached_catalog(mcpclient)
            except SmarterMCPClientException as e:
                self.errors[mcpclient.name] = e.message
                logger.warning("skipping MCPClient %s: %s", mcpclient.name, e)
                continue
            self.connected.append(mcpclient)
            acts_for_user = is_staff_endpoint_url(mcpclient.endpoint_url)
            view = approved_view(mcpclient, catalog)
            if view.withheld:
                self.withheld[mcpclient.name] = view.withheld
            self.add_tools(mcpclient, catalog.tools, view, acts_for_user)
            if catalog.has_resources and mcpclient.allowed_resources:
                self.add_read_resource(mcpclient, acts_for_user)
            if mcpclient.include_instructions and catalog.instructions and view.instructions:
                instructions = self.screened_instructions(mcpclient, catalog.instructions)
                if instructions:
                    self.instructions[mcpclient.name] = truncate(instructions.strip(), MAX_INSTRUCTIONS_CHARACTERS)
        return self

    def screen(self, mcpclient: MCPClient, name: str, definition: SmarterDictType) -> Optional[SmarterDictType]:
        """
        Return a definition as the LLMClient's definition Guardrails left it, or None if one blocked it.

        :param mcpclient: The MCPClient whose server wrote the definition.
        :param name: The tool's name, or ``instructions``, for :attr:`blocked`.
        :param definition: The definition.
        :returns: The definition, possibly redacted, or None.
        """
        if self.guardrails is None:
            return definition
        verdict = screen_definition(self.guardrails, definition)
        if verdict.blocked:
            self.blocked.setdefault(mcpclient.name, []).append(name)
            logger.info("a definition guardrail blocked %s of the %s MCP server.", name, mcpclient.name)
            return None
        return verdict.definition

    def screened_instructions(self, mcpclient: MCPClient, instructions: str) -> Optional[str]:
        """
        Return a server's instructions as the definition Guardrails left them.

        :param mcpclient: The MCPClient whose server wrote the instructions.
        :param instructions: The instructions.
        :returns: The instructions, possibly redacted, or None if a Guardrail blocked them.
        """
        screened = self.screen(mcpclient, "instructions", instructions_definition(instructions))
        if screened is None:
            return None
        text = screened.get("instructions")
        if not isinstance(text, str):
            return None
        return text

    def add_tools(
        self, mcpclient: MCPClient, tools: list[MCPToolInfo], view: ApprovedView, acts_for_user: bool
    ) -> None:
        """
        Add the function tools of an MCPClient's tools that it allows, whose definitions are approved and not blocked.

        :param mcpclient: The MCPClient.
        :param tools: The tools of its server's catalog.
        :param view: Which of the catalog's definitions are approved, from
            :func:`~smarter.apps.backoffice.mcpclient.pins.approved_view`.
        :param acts_for_user: Whether the server is this platform's staff-only MCPServer endpoint, whose results are
            never cached.
        """
        for tool in tools:
            if not is_tool_allowed(mcpclient, tool.name):
                continue
            if tool.name not in view.tool_names:
                continue
            if self.guardrails is not None:
                screened = self.screen(mcpclient, tool.name, tool_definition_json(tool_definition(tool)))
                if screened is None:
                    continue
                tool = screened_tool(tool, screened)
            read_only = tool.read_only is True
            function = MCPFunction(
                name=self.function_name(mcpclient, tool.name),
                mcpclient=mcpclient,
                kind=TOOL,
                tool_name=tool.name,
                read_only=read_only,
                confirm=needs_confirmation(mcpclient, tool),
                approve=needs_approval(mcpclient, tool),
                cacheable=read_only and not acts_for_user,
            )
            label = tool.title or tool.name
            description = f"{label}, from the {mcpclient.name} MCP server. {tool.description}".strip()
            self.add_function(function, description, input_schema(tool))

    def add_read_resource(self, mcpclient: MCPClient, acts_for_user: bool) -> None:
        """
        Add the function tool that reads an MCPClient's allowed resources.

        :param mcpclient: The MCPClient.
        :param acts_for_user: Whether the server is this platform's staff-only MCPServer endpoint, whose results are
            never cached.
        """
        function = MCPFunction(
            name=self.function_name(mcpclient, READ_RESOURCE),
            mcpclient=mcpclient,
            kind=READ_RESOURCE,
            read_only=True,
            cacheable=not acts_for_user,
        )
        patterns = ", ".join(mcpclient.allowed_resources or [])
        description = (
            f"Read a resource from the {mcpclient.name} MCP server, by its URI. "
            f"Resource URIs must match one of: {patterns}"
        )
        parameters = {
            "type": "object",
            "properties": {"uri": {"type": "string", "description": "The URI of the resource."}},
            "required": ["uri"],
        }
        self.add_function(function, description, parameters)

    def system_prompt(self) -> Optional[str]:
        """
        Return the MCP servers' instructions, for the system prompt.

        :returns: The instructions, or None if no server has any.
        """
        if not self.instructions:
            return None
        sections = [
            f'{MCP_INSTRUCTIONS_PREFIX}{name}" MCP server, whose tools are named mcp<n>_...:\n{instructions}'
            for name, instructions in self.instructions.items()
        ]
        return "\n\n".join(sections)

    def mcpclient_for(self, function_name: str) -> Optional[MCPClient]:
        """
        Return the MCPClient that offers a function.

        :param function_name: The function that the LLM called.
        :returns: The MCPClient, or None for a function that isn't one of this toolkit's.
        """
        function = self.functions.get(function_name)
        return function.mcpclient if function else None

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's.

        :param function_name: The function that the LLM called.
        :returns: True for one of the MCP servers' tools, or their resource reads.
        """
        return function_name in self.functions

    def display_name(self, function_name: str) -> str:
        """
        Return an MCP tool's own name, without the server's number that prefixes its function.

        :param function_name: The function that the LLM called.
        :returns: The tool's name, or the function's name for a resource read.
        """
        function = self.functions.get(function_name)
        if function is None or not function.tool_name:
            return function_name
        return function.tool_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the name of the MCPClient that offers a function.

        :param function_name: The function that the LLM called.
        :returns: The MCPClient's name, or None for a function that isn't one of this toolkit's.
        """
        mcpclient = self.mcpclient_for(function_name)
        if mcpclient is None:
            return None
        return mcpclient.name

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call of an MCP tool before it runs.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: An approver, for a tool that its MCPClient requires one to approve (see :func:`needs_approval`), the
            person in the chat, for a tool that it requires them to confirm (see :func:`needs_confirmation`), or nobody.
        """
        function = self.functions.get(function_name)
        if function is None:
            return ToolWait.NONE
        if function.approve:
            return ToolWait.APPROVER
        if function.confirm:
            return ToolWait.USER
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return the record locator of the MCPClient whose budget must allow a call of its tool.

        :param function_name: The function that the LLM called.
        :returns: The MCPClient's record locator, or None for a function that isn't one of this toolkit's.
        """
        mcpclient = self.mcpclient_for(function_name)
        if mcpclient is None:
            return None
        return mcpclient.record_locator

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer an MCP tool's call, charged to its MCPClient, which the call's record names.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result, the MCPClient's record locator, and its id, name and tool for the record.
        """
        mcpclient = self.mcpclient_for(function_name)
        output = self.call(function_name, arguments)
        result = ToolCallAnswer(output=output)
        if mcpclient is None:
            return result
        result.record[_InternalKeys.SMARTER_MCPCLIENT_KEY] = {
            "id": mcpclient.id,  # type: ignore[attr-defined]
            "name": mcpclient.name,
            "tool": self.functions[function_name].tool_name,
        }
        result.resource_locators.append(mcpclient.record_locator)
        return result

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return whether an MCP call's result may be cached: a call that only reads, of an MCPClient with a ``cache_ttl``.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: True for a cacheable call.
        """
        function = self.functions[function_name]
        if not function.cacheable:
            return False
        has_cache_ttl = bool(function.mcpclient.cache_ttl)
        return has_cache_ttl

    def call(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> str:
        """
        Run a tool call, and return its result as text for the LLM.

        Errors, including an unreachable server and errors that the tool reports, are
        returned as text that begins with ``Error:``, so that the LLM can recover.

        A cacheable call (see :attr:`MCPFunction.cacheable`) is cached for the MCPClient's
        ``cache_ttl`` seconds, by :func:`~smarter.lib.cache.tool_results.cached_tool_call`.
        Errors are never cached. A cached result sends ``mcpclient_tool_responded``, or
        ``mcpclient_resource_read``, with ``cached=True``.

        :param function_name: The function name that the LLM called.
        :param arguments: The function's arguments.
        :returns: The result, or a description of the error.
        """
        function = self.functions.get(function_name)
        if function is None:
            return f"Error: {function_name} is not an MCP tool."
        mcpclient = function.mcpclient
        arguments = arguments if isinstance(arguments, dict) else {}
        target = function.tool_name or READ_RESOURCE
        mcpclient_tool_called.send(sender=self.__class__, mcpclient=mcpclient, tool_name=target, arguments=arguments)

        def run() -> str:
            """
            Check that the MCPClient allows the call, and send it to the MCP server through the tool runner.

            :returns: The result, as text for the LLM.
            :raises SmarterMCPClientToolError: If the tool reports an error, which isn't cached.
            :raises SmarterMCPClientPermissionError: If the MCPClient doesn't allow the tool or the resource.
            """
            # resolved here, in the app, only when the cache misses: the credential is read from
            # its Secret, and the permissions checked, before anything leaves for the runner.
            connection = MCPServerConnection(mcpclient, end_user=current_end_user())
            uri = str(arguments.get("uri", ""))
            if function.kind == READ_RESOURCE:
                connection.require_allowed_resource(uri)
            else:
                connection.require_allowed_tool(function.tool_name or "")
            operation: MCPOperation = READ_RESOURCE if function.kind == READ_RESOURCE else TOOL
            result = run_mcp_call(
                connection,
                operation,
                tool_name=function.tool_name or "",
                uri=uri,
                arguments=arguments,
            )
            text = result_text(result.value)
            if result.is_error:
                # raised, rather than returned, so that an error is never cached.
                raise SmarterMCPClientToolError(text)
            return text

        # a call that may change something, or that this platform's staff-only MCPServer endpoint answers for
        # the user who is chatting, is never cached. Changing how the MCPClient connects changes its
        # fingerprint, and so the key.
        timeout = mcpclient.cache_ttl if function.cacheable else 0
        # a server that learns who the user is may answer each user differently.
        user_key = current_end_user_key() if mcpclient.send_user_id else ""
        key = (mcpclient.pk, mcpclient.fingerprint, function.kind, target, user_key)
        try:
            result = cached_tool_call(TOOL_CACHE_NAMESPACE, key, arguments, timeout, run)
        except SmarterMCPClientToolError as e:
            text = f"Error: {e.message}"
            mcpclient_tool_responded.send(
                sender=self.__class__,
                mcpclient=mcpclient,
                tool_name=target,
                is_error=True,
                characters=len(text),
                cached=False,
            )
            return text
        except SmarterMCPClientException as e:
            # the receivers log the error, which must not name the chat's signed-in user, or the resource that was read.
            error = redact_user_id(e.message)
            uri = str(arguments.get("uri", ""))
            if function.kind == READ_RESOURCE and uri:
                error = error.replace(uri, "<uri>")
            mcpclient_tool_failed.send(sender=self.__class__, mcpclient=mcpclient, tool_name=target, error=error)
            return f"Error: {e.message}"
        text = str(result.value)
        if function.kind == READ_RESOURCE:
            mcpclient_resource_read.send(
                sender=self.__class__,
                mcpclient=mcpclient,
                uri=str(arguments.get("uri", "")),
                characters=len(text),
                cached=result.cached,
            )
        else:
            mcpclient_tool_responded.send(
                sender=self.__class__,
                mcpclient=mcpclient,
                tool_name=target,
                is_error=False,
                characters=len(text),
                cached=result.cached,
            )
        return text or "(the tool returned no content)"


__all__ = ["MCPFunction", "MCPToolkit"]
