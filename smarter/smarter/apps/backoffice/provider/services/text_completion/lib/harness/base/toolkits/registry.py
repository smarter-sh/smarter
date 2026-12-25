"""
The prompt's toolkits, by name, and the function names that each one offered the LLM (ADR-050).

A toolkit is loaded by a loader in its own app (see :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders`), which
reads what it needs of the prompt through the harness, as a :class:`~smarter.apps.backoffice.llmtool.toolkit.ToolkitHost`.
This mixin offers each toolkit's tools, records which toolkit offered each function, and refuses a function that two
toolkits offer, so the order of the toolkits never decides which one answers a call.
"""

from collections.abc import Iterable
from typing import Optional

from smarter.apps.backoffice.llmtool.plugin.toolkit import PluginToolkit
from smarter.apps.backoffice.llmtool.toolkit import (
    NeedsToolRounds,
    Toolkit,
    WithdrawsTools,
)
from smarter.apps.backoffice.llmtool.toolkit_loaders import ToolkitLoader
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoice,
    PromptChatApiToolConfirmation,
)
from smarter.apps.backoffice.prompt.signals import (
    llm_tool_presented,
    llm_tools_withdrawn,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.guardrails import (
    GuardrailsMixin,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
    role_of,
    with_content,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib import logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text, system_message
from smarter.lib.openai.tools import function_name_of

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ToolkitRegistryMixin(GuardrailsMixin):
    """
    Hold the prompt's toolkits, and the names of the functions that they offered.

    It builds on :class:`~.guardrails.GuardrailsMixin`, whose Guardrails the loaders use, e.g. to screen what MCP
    servers say about their tools. With it, the harness is a :class:`~smarter.apps.backoffice.llmtool.toolkit.ToolkitHost`.
    """

    prompt_plugin_toolkit: Optional[PluginToolkit] = None
    """The toolkit of the LLMClient's plugins, built the first time that it's needed.

    See :meth:`plugin_toolkit`.
    """

    confirmation: Optional[PromptChatApiToolConfirmation] = None
    """The MCP tool call that the current prompt paused for, until the user allows or denies it.

    See :class:`~.confirmations.ConfirmationsMixin`.
    """

    content_choice: Optional[PromptChatApiContentChoice] = None
    """The question that the current prompt paused for, until the user answers or skips it.

    See :class:`~.content_choices.ContentChoicesMixin`.
    """

    def offer_toolkits(self, loaders: Iterable[ToolkitLoader]) -> None:
        """
        Load the prompt's toolkits of these kinds, and offer the LLM their tools.

        A kind that the prompt already has is loaded again, in place of the one before, e.g. when an Interview offers
        the LLMClient's tools for a step.

        :param loaders: The loaders, in the order in which their tools are offered.
        """
        for loader in loaders:
            self.withdraw_toolkit(loader.name)
            toolkit = loader.load(self)
            if toolkit is None:
                continue
            self.offer_toolkit(loader.name, toolkit)

    def offer_toolkit(self, name: str, toolkit: Toolkit) -> None:
        """
        Offer the LLM a toolkit's tools, and keep the toolkit for the prompt, by its name.

        :param name: The toolkit's name, e.g. ``mcp``: see :mod:`smarter.apps.backoffice.llmtool.toolkit_loaders`.
        :param toolkit: The toolkit.
        :raises SmarterConfigurationError: If another toolkit of the prompt already offered one of its functions.
        """
        self.withdraw_toolkit(name)
        tools = toolkit.tools
        for tool in tools:
            self.offer_function(function_name_of(tool), toolkit)
        if self.tools is None:
            self.tools = []
        for tool in tools:
            self.tools.append(tool)
            llm_tool_presented.send(sender=self.offer_toolkit, tool=tool, plugin=None)
        self.offered_toolkits[name] = toolkit
        logger.debug("offered the %s toolkit, with %s tools", name, len(tools))

    def offer_function(self, function_name: str, toolkit: Toolkit) -> None:
        """
        Record that a toolkit offered a function, so that the LLM may call it.

        :param function_name: The function's name.
        :param toolkit: The toolkit that answers its calls.
        :raises SmarterConfigurationError: If another toolkit of the prompt already offered it.
        """
        owner = self.offered_functions.get(function_name)
        if owner is not None and owner is not toolkit:
            raise SmarterConfigurationError(
                f"Two of the prompt's toolkits offer the function {function_name}: "
                f"{type(owner).__name__} and {type(toolkit).__name__}."
            )
        self.offered_functions[function_name] = toolkit

    def withdraw_toolkit(self, name: str) -> None:
        """
        Stop offering a toolkit's tools, e.g. an Interview's cart once it is checked out.

        :param name: The toolkit's name. A name that the prompt has no toolkit of is ignored.
        """
        toolkit = self.offered_toolkits.pop(name, None)
        if toolkit is None:
            return
        withdrawn = []
        for function_name, owner in self.offered_functions.items():
            if owner is toolkit:
                withdrawn.append(function_name)
        for function_name in withdrawn:
            del self.offered_functions[function_name]
        self.remove_tools(withdrawn)

    def remove_tools(self, function_names: list[str]) -> None:
        """
        Remove tools from the request, by their functions' names.

        :param function_names: The names of the functions whose tools are no longer offered.
        """
        if not function_names or self.tools is None:
            return
        offered = []
        for tool in self.tools:
            if function_name_of(tool) not in function_names:
                offered.append(tool)
        self.tools = offered

    def withdraw_tools_after_results(self) -> None:
        """
        Withdraw the tools that the LLM may no longer call once a tool's result entered the prompt.

        Each toolkit that is a :class:`~smarter.apps.backoffice.llmtool.toolkit.WithdrawsTools` decides, e.g. the
        memory toolkit, which no longer saves a fact. Its functions stay offered, so that a call of one is refused by
        the toolkit, rather than failing the prompt.
        """
        if not isinstance(self.messages, list):
            return
        for toolkit in self.offered_toolkits.values():
            if not isinstance(toolkit, WithdrawsTools):
                continue
            withdrawn = toolkit.withdraw_after_tool_results(self.messages)
            if not withdrawn:
                continue
            self.remove_tools(withdrawn)
            llm_tools_withdrawn.send(
                sender=self.withdraw_tools_after_results, prompt=self.prompt, function_names=withdrawn
            )

    def most_tool_rounds(self) -> int:
        """
        Return the most requests of this prompt that offer the LLM its tools.

        :returns: ``smarter_settings.max_tool_rounds``, or more if one of the prompt's toolkits is a
            :class:`~smarter.apps.backoffice.llmtool.toolkit.NeedsToolRounds` that needs more.
        """
        most = smarter_settings.max_tool_rounds
        for toolkit in self.offered_toolkits.values():
            if isinstance(toolkit, NeedsToolRounds):
                most = max(most, toolkit.tool_rounds)
        return most

    def toolkit_named(self, name: str) -> Optional[Toolkit]:
        """
        Return the prompt's toolkit of a name.

        :param name: The toolkit's name, e.g. ``mcp``.
        :returns: The toolkit, or None if the prompt has none of that name.
        """
        toolkit = self.offered_toolkits.get(name)
        return toolkit

    def is_withdrawn(self, function_name: str) -> bool:
        """
        Return whether a function was offered in this prompt, but its tool left the requests since.

        A toolkit that is a :class:`~smarter.apps.backoffice.llmtool.toolkit.WithdrawsTools` withdraws some of its
        tools once a tool's result entered the thread (:meth:`withdraw_tools_after_results`). The function stays
        offered, so that its toolkit refuses a late call of it, rather than the prompt failing.

        :param function_name: The function's name.
        :returns: True if the function was offered and its tool is no longer in the requests.
        """
        if not self.is_offered(function_name):
            return False
        if self.tools is None:
            return False
        for tool in self.tools:
            if function_name_of(tool) == function_name:
                return False
        return True

    def is_offered(self, function_name: str) -> bool:
        """
        Return whether a toolkit of the prompt offered a function, so that the LLM may call it.

        :param function_name: The function's name.
        :returns: True if the LLM was offered it.
        """
        offered = function_name in self.offered_functions
        return offered

    def plugin_toolkit(self) -> PluginToolkit:
        """
        Return the toolkit of the LLMClient's plugins.

        It is built once the prompt's owner is known, which is then set for the rest of the prompt.

        :returns: The toolkit.
        """
        toolkit = self.prompt_plugin_toolkit
        if toolkit is not None:
            return toolkit
        toolkit = PluginToolkit(user_profile=self.user_profile)
        if self.user_profile is not None:
            self.prompt_plugin_toolkit = toolkit
        return toolkit

    def toolkits(self) -> list[Optional[Toolkit]]:
        """
        Return the prompt's toolkits: those that it offered, then its plugins'.

        :returns: The toolkits.
        """
        toolkits: list[Optional[Toolkit]] = list(self.offered_toolkits.values())
        toolkits.append(self.plugin_toolkit())
        return toolkits

    def tool_display_name(self, function_name: str) -> str:
        """
        Return the name that people know a tool call's function by, for progress messages.

        A plugin's function name is symbolic, e.g. ``smarter_plugin_0000000016``, so its PluginMeta's name is returned
        instead, and an MCP or Extension tool's own name, without the prefix of its function. Each toolkit decides (see
        :meth:`~.base.tools.ToolCallDispatcher.display_name`). Anything else, e.g. a plugin that can't be found, is
        returned as is.

        :param function_name: The function name that the LLM called.
        :returns: The tool's name, as users know it.
        """
        dispatcher = self.tool_dispatcher()
        return dispatcher.display_name(function_name)

    def replace_system_instructions(self, marker: str, instructions: Optional[str]) -> None:
        """
        Put instructions at the end of the system prompt, in place of those that start with the same marker.

        The persisted thread keeps the system message that an earlier prompt extended, so its instructions are
        replaced, never added again. A thread without a system message starts with one.

        :param marker: The text that starts the instructions, e.g. the MCP servers' heading.
        :param instructions: The instructions, which start with ``marker``. None or empty changes nothing.
        """
        if not instructions or not isinstance(self.messages, list):
            return
        for i, message in enumerate(self.messages):
            if role_of(message) != OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
                continue
            content = content_text(content_of(message))
            # split(marker, 1)[0] is the text before the marker: the system prompt without the earlier instructions.
            content = content.split(marker, 1)[0].rstrip()
            if content:
                content = f"{content}\n\n{instructions}"
            else:
                content = instructions
            self.messages[i] = with_content(message, content)
            return
        self.messages.insert(0, system_message(instructions))

    def media_charges(self, llmclient_locator: str) -> tuple[list[str], Optional[int]]:
        """
        Return who pays for the prompt's files: the LLMClient, and whoever pays for its completion.

        :param llmclient_locator: The LLMClient's record locator.
        :returns: The record locators to charge (the LLMClient, the person billed, their account, and the Smarter API
            key, if any), and the id of the user billed, for the journal.
        """
        charged = [llmclient_locator]
        user_id = None
        billed_user_profile = self.billed_user_profile
        if billed_user_profile is not None:
            charged.append(billed_user_profile.record_locator)
            charged.append(billed_user_profile.account.record_locator)
            user_id = billed_user_profile.user.pk
        if self.smarter_api_key is not None:
            charged.append(self.smarter_api_key.record_locator)
        return charged, user_id


__all__ = ["ToolkitRegistryMixin"]
