"""
The protocol of a toolkit: everything that offers the LLM tools, and answers its calls of them.

An LLMClient's tools come from many resources: its plugins, MCP servers, Extensions and Vectorsearches, an
Interview's cart, and the memory of each visitor. Each kind has a toolkit, in the app that owns the resource, and
every toolkit answers the same questions about the functions that it owns: whether a function is its own, the name
that people know it by, which resource's budget a call needs, the call's result, and whether that result may be
cached. A harness asks those questions of the prompt's toolkits through
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.tools.ToolCallDispatcher`, so it
never needs to know one kind of tool from another (issue #1323).

:class:`Toolkit` is a structural protocol: a toolkit doesn't subclass it, it has its methods. The toolkits are:

- :class:`~smarter.apps.backoffice.llmtool.plugin.toolkit.PluginToolkit`, the LLMClient's plugins;
- :class:`~smarter.apps.backoffice.llmtool.extension.toolkit.ExtensionToolkit`, its Extensions;
- :class:`~smarter.apps.backoffice.mcpclient.toolkit.MCPToolkit`, its MCP servers;
- :class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`, its Vectorsearches;
- :class:`~smarter.apps.frontoffice.interview.llm.cart.CartToolkit`, an order Interview's cart;
- :class:`~smarter.apps.backoffice.visitor.memories.toolkit.MemoryToolkit`, what it remembers about a visitor.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional, Protocol

from pydantic import JsonValue

from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from .plugin.base import PluginBase


@dataclass
class ToolCallAnswer:
    """What a toolkit's answer to one tool call holds, for the LLM and for the harness's records."""

    output: JsonValue
    """The tool's result, for the LLM."""

    resource_locators: list[str] = field(default_factory=list)
    """The record locators of the resources that the call used, which the call is charged to, e.g. an MCPClient."""

    record: SmarterDictType = field(default_factory=dict)
    """What the call's record says about the resource that answered it, by key, e.g. its MCPClient's id and name."""

    plugin: Optional["PluginBase"] = None
    """The plugin that answered the call, if a plugin did: its call is charged and recorded as a plugin's."""


class Toolkit(Protocol):
    """The questions that a harness asks a toolkit about a function: see the module's docstring."""

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function that the LLM called is one of this toolkit's.

        :param function_name: The function's name, as the LLM called it.
        :returns: True if this toolkit answers it.
        """
        ...

    def display_name(self, function_name: str) -> str:
        """
        Return the name that people know one of this toolkit's functions by, e.g. for the chat's progress messages.

        :param function_name: The function's name, as the LLM called it.
        :returns: The tool's name, or the function's name if the toolkit has no better one.
        """
        ...

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return the record locator of the resource whose budget must allow a call of one of this toolkit's functions.

        :param function_name: The function's name, as the LLM called it.
        :returns: The resource's record locator, or None if no budget applies to the call.
        """
        ...

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a call of one of this toolkit's functions.

        :param function_name: The function's name, as the LLM called it.
        :param arguments: The call's arguments.
        :returns: The result, the resources that it used, and what the call's record says about them.
        """
        ...

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return whether a call's result leaves the prompt's answer cacheable.

        :param function_name: The function's name, as the LLM called it.
        :param result: The call's result, which is neither empty nor an error.
        :returns: True if a call of the function with the same arguments would give the same result.
        """
        ...


__all__ = ["ToolCallAnswer", "Toolkit"]
