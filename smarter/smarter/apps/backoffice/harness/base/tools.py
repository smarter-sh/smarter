"""
Which toolkit answers each of the LLM's tool calls, whatever kind of tool it calls.

The LLM calls a tool by its function's name, e.g. ``ext_weather_get_weather`` or ``smarter_plugin_0000000016``, and the
toolkit that owns the function answers it: a plugin's, an MCP server's, an Extension's, a Vectorsearch's, an order's
cart or memory (see :mod:`smarter.apps.backoffice.llmtool.toolkit`). :class:`ToolCallDispatcher` holds the prompt's
toolkits, finds the one that owns a function, and asks it the questions that a harness has about a call: the tool's name
for people and its resource's, who must agree to the call before it runs, whether a budget forbids the call, the call's
answer, and whether that answer leaves the prompt cacheable. A harness asks the dispatcher, so it handles every kind of
tool the same way, and a new kind of tool is a new toolkit, with no change to any harness.
"""

from collections.abc import Iterable
from typing import Optional

from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.toolkit import (
    RemembersConsent,
    ToolCallAnswer,
    Toolkit,
    ToolWait,
)
from smarter.apps.core.account.models import (
    SmarterBudgetExceededError,
    charge_authorization,
)
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import json
from smarter.lib.cache.tool_results import is_error_result
from smarter.lib.typing import SmarterDictType


class ToolCallDispatcher:
    """
    Answer the questions that a harness has about a tool call, with the toolkit that owns its function.

    :param toolkits: The prompt's toolkits, in the order in which they are asked whether they own a function. A
        toolkit that the prompt doesn't have is None, and is left out.

    **Example usage**::

        dispatcher = ToolCallDispatcher([extension_toolkit, mcp_toolkit, plugin_toolkit])
        refusal = dispatcher.budget_refusal(function_name, "SmarterHarness")
        if refusal is None:
            result = dispatcher.answer(function_name, arguments)
    """

    def __init__(self, toolkits: Iterable[Optional[Toolkit]]):
        self.toolkits: list[Toolkit] = []
        for toolkit in toolkits:
            if toolkit is not None:
                self.toolkits.append(toolkit)

    def toolkit_for(self, function_name: str) -> Optional[Toolkit]:
        """
        Return the toolkit that owns a function.

        :param function_name: The function that the LLM called.
        :returns: The first toolkit that owns it, or None if none does.
        """
        for toolkit in self.toolkits:
            if toolkit.owns(function_name):
                return toolkit
        return None

    def display_name(self, function_name: str) -> str:
        """
        Return the name that people know a function's tool by, e.g. for the chat's progress messages.

        :param function_name: The function that the LLM called.
        :returns: Its toolkit's name for it, or the function's name if no toolkit owns it.
        """
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            return function_name
        return toolkit.display_name(function_name)

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the name of the resource that offers a function, e.g. its MCPClient's, for the person.

        :param function_name: The function that the LLM called.
        :returns: Its toolkit's answer, or None if no toolkit owns it.
        """
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            return None
        return toolkit.resource_name(function_name)

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call of a function before it runs.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: Its toolkit's answer, or nobody if no toolkit owns it.
        """
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            return ToolWait.NONE
        return toolkit.waits_for(function_name, arguments)

    def can_always_allow(self, function_name: str) -> bool:
        """
        Return whether the person may agree to calls of a function for good.

        :param function_name: The function that the LLM called.
        :returns: Its toolkit's answer, or False if the toolkit doesn't remember consent.
        """
        toolkit = self.toolkit_for(function_name)
        if not isinstance(toolkit, RemembersConsent):
            return False
        return toolkit.can_always_allow(function_name)

    def allow_always(self, function_name: str) -> None:
        """
        Tell a function's toolkit that the person agreed for good to the call that is answered next.

        :param function_name: The function that the LLM called.
        """
        toolkit = self.toolkit_for(function_name)
        if isinstance(toolkit, RemembersConsent):
            toolkit.allow_always(function_name)

    def budget_refusal(self, function_name: str, charged_by: str) -> Optional[str]:
        """
        Check the budget of the resource that a tool call would use, e.g. its plugin or MCPClient.

        :param function_name: The function that the LLM called.
        :param charged_by: The name of the harness, for the budget's log.
        :returns: The tool response that tells the LLM why the tool cannot be used, as JSON, or None if it can.
        """
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            return None
        resource_locator = toolkit.budget_resource(function_name)
        if resource_locator is None:
            return None
        try:
            charge_authorization(resource_locator, charged_by)
        except SmarterBudgetExceededError as e:
            refusal = {"error": "budget_exceeded", "message": e.message}
            return json.dumps(refusal)
        return None

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a tool call with the toolkit that owns its function.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The toolkit's answer.
        :raises SmarterConfigurationError: If no toolkit owns the function, or its toolkit can't answer it.
        """
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            raise SmarterConfigurationError(f"no toolkit of this prompt has the function '{function_name}'.")
        return toolkit.answer(function_name, arguments)

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return whether a tool call leaves the prompt's answer cacheable.

        A call that returned nothing, or an error by :func:`~smarter.lib.cache.tool_results.is_error_result`, such as
        a budget refusal, is not. Otherwise the function's toolkit decides.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: True if the prompt's answer may still be cached.
        """
        output: JsonValue = result.output
        if output is None or output == "":
            return False
        if is_error_result(output):
            return False
        toolkit = self.toolkit_for(function_name)
        if toolkit is None:
            return False
        return toolkit.cacheable(function_name, result)


__all__ = ["ToolCallDispatcher"]
