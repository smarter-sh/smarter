"""The receivers that turn the signals that a prompt sends into progress events."""

import json as std_json  # one-line JSON: smarter.lib.json.dumps always indents
from typing import TYPE_CHECKING, Any, Optional

from django.dispatch import receiver

from smarter.apps.backoffice.harness.signals import (
    chat_plugin_called,
    chat_request,
    llm_tool_requested,
    llm_tool_responded,
)
from smarter.apps.backoffice.mcpclient.signals import (
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_responded,
)
from smarter.lib.typing import SmarterDictType

from .events import PromptProgressEvents, emit

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
    from smarter.apps.backoffice.mcpclient.models import MCPClient


MAX_ARGUMENTS_LENGTH = 500
"""The most characters of a tool call's arguments that an event carries."""

MAX_RESULT_LENGTH = 2_000
"""The most characters of a tool's result that an event carries.

The prompt's response carries all of it.
"""


def _arguments_text(arguments: Any) -> str:
    """A tool call's arguments, as text, truncated for display."""
    text = arguments if isinstance(arguments, str) else std_json.dumps(arguments, default=str)
    return text if len(text) <= MAX_ARGUMENTS_LENGTH else text[:MAX_ARGUMENTS_LENGTH] + "..."


def _result_text(result: Any) -> str:
    """A tool's result, as text, truncated for display."""
    text = result if isinstance(result, str) else std_json.dumps(result, default=str)
    if len(text) <= MAX_RESULT_LENGTH:
        return text
    return text[:MAX_RESULT_LENGTH] + "..."


def _tool_name(tool_call: Any) -> str:
    """The function name of a serialized tool call."""
    function = tool_call.get("function") if isinstance(tool_call, dict) else None
    return str(function.get("name", "")) if isinstance(function, dict) else ""


def _is_tool_call_loop(sender: Any) -> bool:
    """
    True for the signals that the provider's tool call loop sends.

    The built-in functions (e.g. the calculator) send ``llm_tool_requested`` and
    ``llm_tool_responded`` themselves too, which would duplicate the loop's events.
    """
    return getattr(sender, "__name__", "") == "process_tool_call"


@receiver(chat_request, dispatch_uid="smarter.apps.backoffice.prompt.progress.chat_request")
def handle_chat_request(sender, iteration: Optional[int] = None, **kwargs):
    """
    A request to the LLM: the prompt itself, or the results of its tool calls.

    Emits an ``LLM_REQUEST`` progress event.

    :param sender: The object that sent the signal.
    :param iteration: The request's iteration: 1 for the prompt, more than 1 for tool results.
    :param kwargs: Other signal arguments, unused.
    """
    if iteration and iteration > 1:
        emit(PromptProgressEvents.LLM_REQUEST, "Sending the tool results to the LLM", iteration=iteration)
    else:
        emit(PromptProgressEvents.LLM_REQUEST, "Sending the prompt to the LLM", iteration=iteration or 1)


@receiver(llm_tool_requested, dispatch_uid="smarter.apps.backoffice.prompt.progress.llm_tool_requested")
def handle_llm_tool_requested(
    sender, tool_call: Optional[SmarterDictType] = None, tool_name: Optional[str] = None, **kwargs
):
    """
    The LLM called a tool.

    ``tool_name`` is the tool's name as users know it, e.g. a plugin's name rather than its
    symbolic function name, ``smarter_plugin_0000000016``, which is sent as ``function``.
    """
    if not _is_tool_call_loop(sender):
        return
    function = _tool_name(tool_call)
    name = tool_name or function
    arguments = (tool_call or {}).get("function", {}).get("arguments", "")
    emit(
        PromptProgressEvents.TOOL_REQUESTED,
        f"Calling tool {name}",
        tool=name,
        function=function,
        arguments=_arguments_text(arguments),
    )


@receiver(llm_tool_responded, dispatch_uid="smarter.apps.backoffice.prompt.progress.llm_tool_responded")
def handle_llm_tool_responded(
    sender,
    tool_call: Optional[SmarterDictType] = None,
    tool_name: Optional[str] = None,
    tool_response: Any = None,
    **kwargs,
):
    """
    A tool returned its result to the LLM: emit a ``TOOL_RESPONDED`` progress event, with the result.

    :param sender: The function that sent the signal.
    :param tool_call: The tool call.
    :param tool_name: The tool's name as users know it: see :func:`handle_llm_tool_requested`.
    :param tool_response: The result, as the LLM reads it.
    :param kwargs: Other signal arguments, unused.
    """
    if not _is_tool_call_loop(sender):
        return
    function = _tool_name(tool_call)
    name = tool_name or function
    emit(
        PromptProgressEvents.TOOL_RESPONDED,
        f"Tool {name} responded",
        tool=name,
        function=function,
        result=_result_text(tool_response),
    )


@receiver(chat_plugin_called, dispatch_uid="smarter.apps.backoffice.prompt.progress.chat_plugin_called")
def handle_chat_plugin_called(sender, plugin: Optional["PluginBase"] = None, **kwargs):
    """
    The LLM called a plugin: emit a ``PLUGIN_CALLED`` progress event.

    :param sender: The object that sent the signal.
    :param plugin: The plugin that was called.
    :param kwargs: Other signal arguments, unused.
    """
    name = str(getattr(plugin, "name", "") or "")
    emit(PromptProgressEvents.PLUGIN_CALLED, f"Running plugin {name}", plugin=name)


@receiver(mcpclient_tool_called, dispatch_uid="smarter.apps.backoffice.prompt.progress.mcpclient_tool_called")
def handle_mcpclient_tool_called(
    sender, mcpclient: Optional["MCPClient"] = None, tool_name: str = "", arguments: Any = None, **kwargs
):
    """
    The LLM called an MCP server's tool: emit an ``MCP_TOOL_CALLED`` progress event.

    :param sender: The object that sent the signal.
    :param mcpclient: The MCPClient of the server whose tool was called.
    :param tool_name: The tool's name.
    :param arguments: The tool call's arguments.
    :param kwargs: Other signal arguments, unused.
    """
    server = str(getattr(mcpclient, "name", "") or "")
    emit(
        PromptProgressEvents.MCP_TOOL_CALLED,
        f"Calling MCP server {server}: {tool_name}",
        mcpclient=server,
        tool=tool_name,
        arguments=_arguments_text(arguments or {}),
    )


@receiver(mcpclient_tool_responded, dispatch_uid="smarter.apps.backoffice.prompt.progress.mcpclient_tool_responded")
def handle_mcpclient_tool_responded(sender, mcpclient: Optional["MCPClient"] = None, tool_name: str = "", **kwargs):
    """
    An MCP server's tool returned a result: emit an ``MCP_TOOL_RESPONDED`` progress event.

    :param sender: The object that sent the signal.
    :param mcpclient: The MCPClient of the server whose tool responded.
    :param tool_name: The tool's name.
    :param kwargs: Other signal arguments; ``is_error`` says whether the result is an error.
    """
    server = str(getattr(mcpclient, "name", "") or "")
    emit(
        PromptProgressEvents.MCP_TOOL_RESPONDED,
        f"MCP server {server} responded: {tool_name}",
        mcpclient=server,
        tool=tool_name,
        is_error=bool(kwargs.get("is_error", False)),
    )


@receiver(mcpclient_tool_failed, dispatch_uid="smarter.apps.backoffice.prompt.progress.mcpclient_tool_failed")
def handle_mcpclient_tool_failed(
    sender, mcpclient: Optional["MCPClient"] = None, tool_name: str = "", error: str = "", **kwargs
):
    """
    An MCP server's tool could not be called: emit an ``MCP_TOOL_FAILED`` progress event.

    :param sender: The object that sent the signal.
    :param mcpclient: The MCPClient of the server whose tool failed.
    :param tool_name: The tool's name.
    :param error: The error message.
    :param kwargs: Other signal arguments, unused.
    """
    server = str(getattr(mcpclient, "name", "") or "")
    emit(
        PromptProgressEvents.MCP_TOOL_FAILED,
        f"MCP server {server} failed: {tool_name}",
        mcpclient=server,
        tool=tool_name,
        error=error,
    )


__all__ = [
    "handle_chat_plugin_called",
    "handle_chat_request",
    "handle_llm_tool_requested",
    "handle_llm_tool_responded",
    "handle_mcpclient_tool_called",
    "handle_mcpclient_tool_failed",
    "handle_mcpclient_tool_responded",
]
