"""
The protocol of a toolkit: everything that offers the LLM tools, and answers its calls of them.

An LLMClient's tools come from many resources: its plugins, MCP servers, Extensions and Vectorsearches, an Interview's
cart, and the memory of each visitor. Each kind has a toolkit, in the app that owns the resource, and every toolkit
answers the same questions about the functions that it owns: whether a function is its own, the name that people know it
by and the name of the resource that offers it, whether a call waits for a person first, which resource's budget a call
needs, the call's result, and whether that result may be cached. A harness asks those questions of the prompt's toolkits
through :class:`~smarter.apps.backoffice.harness.base.tools.ToolCallDispatcher`, so it never needs to know one kind of
tool from another (ADR-050).

:class:`Toolkit` is a structural protocol: a toolkit doesn't subclass it, it has its methods. Each toolkit but the
plugins' and the cart's is loaded by a function in its own app, which
:mod:`~smarter.apps.backoffice.llmtool.toolkit_loaders` lists, and which reads what it needs of the prompt from the
harness, as a :class:`ToolkitHost`. The toolkits are:

- :class:`~smarter.apps.backoffice.llmtool.plugin.toolkit.PluginToolkit`, the LLMClient's plugins;
- :class:`~smarter.apps.backoffice.llmtool.extension.toolkit.ExtensionToolkit`, its Extensions;
- :class:`~smarter.apps.backoffice.mcpclient.toolkit.MCPToolkit`, its MCP servers;
- :class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`, its Vectorsearches;
- :class:`~smarter.apps.frontoffice.interview.llm.cart.CartToolkit`, an order Interview's cart;
- :class:`~smarter.apps.backoffice.visitor.memories.toolkit.MemoryToolkit`, what it remembers about a visitor;
- :class:`~smarter.apps.backoffice.llmtool.actions.toolkit.ActionToolkit`, the actions that its manifest sets up;
- :class:`~smarter.apps.backoffice.llmtool.media.toolkit.MediaToolkit`, the images and speech that it makes;
- :class:`~smarter.apps.backoffice.llmtool.agents.toolkit.AgentToolkit`, the LLMClients that it may ask.
"""

from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Optional, Protocol, runtime_checkable

from pydantic import JsonValue

from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
    from smarter.apps.backoffice.prompt.models import Prompt
    from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
        SmarterThreadMessage,
    )
    from smarter.apps.core.account.models import UserProfile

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


class ToolWait(StrEnum):
    """
    Who must agree to a tool call before it runs.

    The resource that offers a tool declares it, e.g. an MCPClient's ``requireConfirmation`` patterns. See
    :class:`~smarter.apps.backoffice.harness.base.confirmations.ConfirmationsMixin`.
    """

    NONE = "none"
    """Nobody: the call runs at once."""

    USER = "user"
    """The person in the chat, who allows or denies the call before the prompt goes on."""

    APPROVER = "approver"
    """An approver of the LLMClient's account, who may decide hours later, while the prompt waits."""


class Toolkit(Protocol):
    """The questions that a harness asks a toolkit about a function: see the module's docstring."""

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the tools that this toolkit offers the LLM now, in the OpenAI api's format.

        :returns: The tools' definitions, each with the function's name, description and parameters.
        """
        ...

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

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the name of the resource that offers one of this toolkit's functions, e.g. its MCPClient's.

        :param function_name: The function's name, as the LLM called it.
        :returns: The resource's name, or None for a function that no resource of its own offers, e.g. a cart's.
        """
        ...

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call of one of this toolkit's functions before it runs.

        :param function_name: The function's name, as the LLM called it.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: Nobody, the person in the chat, or an approver.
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


@runtime_checkable
class SignedInOnlyTools(Protocol):
    """A toolkit that leaves out the tools that need a signed-in person, in an anonymous session."""

    signed_in_only: list[str]
    """The names of what was left out, e.g. an MCPClient's, which the chat shows."""


@runtime_checkable
class WithdrawsTools(Protocol):
    """A toolkit that withdraws some of its tools once another tool's result entered the prompt."""

    def withdraw_after_tool_results(self, messages: list["SmarterThreadMessage"]) -> list[str]:
        """
        Withdraw the tools that the LLM may no longer call, once another tool's result is in the thread.

        :param messages: The prompt's thread.
        :returns: The function names that were withdrawn now, whose tools are no longer offered.
        """
        ...


@runtime_checkable
class RemembersConsent(Protocol):
    """
    What a toolkit adds to :class:`Toolkit`, if the person may agree for good to calls that wait for them.

    The toolkit keeps the agreement itself, e.g. App Builder in the rules on the person's own computer.
    """

    def can_always_allow(self, function_name: str) -> bool:
        """
        Return whether the person may agree to calls of a function for good.

        :param function_name: The function's name, as the LLM called it.
        :returns: True if the chat offers it.
        """
        ...

    def allow_always(self, function_name: str) -> None:
        """
        Remember that the person agreed for good to the call that is answered next.

        :param function_name: The function's name, as the LLM called it.
        """
        ...


@runtime_checkable
class NeedsToolRounds(Protocol):
    """
    A toolkit whose work takes more rounds of tool calls than ``smarter_settings.max_tool_rounds`` allows a prompt.

    E.g. App Builder reads references and then writes an app's files, each round building on the last one's results.
    """

    tool_rounds: int
    """The most requests of one prompt that offer the LLM its tools, while the prompt has this toolkit."""


class ToolkitHost(Protocol):
    """
    What a toolkit's loader may use of the prompt's harness.

    Every harness provides it: see
    :class:`~smarter.apps.backoffice.harness.base.toolkits.ToolkitsMixin`.
    """

    @property
    def prompt(self) -> Optional["Prompt"]:
        """Return the prompt, whose LLMClient's manifest says which tools it has."""
        ...

    @property
    def user_profile(self) -> Optional["UserProfile"]:
        """Return the user profile on whose behalf the prompt runs."""
        ...

    @property
    def model(self) -> Optional[str]:
        """Return the LLM's model, some of which can't call tools."""
        ...

    @property
    def messages(self) -> Optional[list["SmarterThreadMessage"]]:
        """Return the prompt's thread, from which a toolkit counts what earlier prompts did."""
        ...

    @property
    def guardrail_pipeline(self) -> Optional["GuardrailPipeline"]:
        """Return the LLMClient's Guardrails, if it has any."""
        ...

    def charged_guardrail_calls(self, llmclient_locator: str) -> AbstractContextManager[None]:
        """
        Journal, and charge, the Guardrails' LLM calls that are made within the context.

        :param llmclient_locator: The record locator of the LLMClient.
        :returns: The context manager.
        """
        ...

    def handle_memory_guardrails(self, fact: str) -> Optional[str]:
        """
        Screen, with the Guardrails, a fact that the LLM saves about the visitor.

        :param fact: The fact.
        :returns: The fact, redacted, or None if a Guardrail blocked it.
        """
        ...

    def handle_action_guardrails(self, text: str) -> Optional[str]:
        """
        Screen, with the Guardrails, text that the LLM wrote for an action.

        :param text: The text.
        :returns: The text, redacted, or None if a Guardrail blocked it.
        """
        ...

    def personalization_paused(self) -> bool:
        """
        Return whether the prompt must not be personalized for its visitor, e.g. during an Interview.

        :returns: True if it must not be.
        """
        ...

    def media_charges(self, llmclient_locator: str) -> tuple[list[str], Optional[int]]:
        """
        Return who pays for the files that the prompt makes.

        :param llmclient_locator: The record locator of the LLMClient.
        :returns: The record locators to charge, and the id of the user who is billed.
        """
        ...

    def append_note(self, content: str) -> None:
        """
        Tell the person what Smarter did, in the chat, without telling the LLM.

        :param content: What to tell the person.
        """
        ...

    def append_error(self, content: str) -> None:
        """
        Tell the person what went wrong, in the chat, without telling the LLM.

        :param content: What to tell the person.
        """
        ...

    def replace_system_instructions(self, marker: str, instructions: Optional[str]) -> None:
        """
        Put instructions at the end of the system prompt, in place of those that start with the same marker.

        :param marker: The text that the instructions start with.
        :param instructions: The instructions, or None to remove those that are there.
        """
        ...


__all__ = [
    "NeedsToolRounds",
    "RemembersConsent",
    "SignedInOnlyTools",
    "ToolCallAnswer",
    "ToolWait",
    "Toolkit",
    "ToolkitHost",
    "WithdrawsTools",
]
