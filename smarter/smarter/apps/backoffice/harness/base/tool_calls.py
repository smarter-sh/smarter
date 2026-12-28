"""
Run the tools that the LLM calls, give it their results, and charge each call and save a row for it.

When the LLM wants a tool, its response carries a tool call instead of an answer: the function's name, e.g.
``smarter_plugin_0000000016``, and its arguments as JSON. The harness must answer every tool call with a ``tool``
message before it sends the conversation back, or the provider refuses it. This module answers one call at a time,
in :meth:`ToolCallsMixin.process_tool_call`, which does these steps in order:

1. **Check that the function was offered** in this prompt, by one of its toolkits
   (:meth:`~.toolkits.registry.ToolkitRegistryMixin.is_offered`). A name that wasn't is a bug, and raises.
2. **Check the budgets.** A budget that forbids charges to the call's plugin or MCP server answers the call with a
   refusal that the LLM can explain to the person (:meth:`~ToolCallsMixin.tool_budget_refusal`).
3. **Run the call** with the toolkit that owns the function (:meth:`~ToolCallsMixin.answer_tool_call`), which
   the base harness's :class:`~smarter.apps.backoffice.harness.base.tools.ToolCallDispatcher`
   finds: a plugin's, an MCP server's, an Extension's or a Vectorsearch's, or one that Smarter answers itself, e.g.
   an order's cart, memory, an action, media or another LLMClient (see :mod:`smarter.apps.backoffice.llmtool.toolkit`).

4. **Decide whether the prompt's answer can still be cached.** A tool whose result may change, or that writes,
   makes it uncacheable (:meth:`~.caching.PromptCacheMixin.tool_call_is_cacheable`).
5. **Screen the result with the tool Guardrails**, because a web page or an api's answer may carry instructions
   written to steer the LLM, then add it to the thread as the ``tool`` message that answers the call.
6. **Charge the call, and save a row for it.** The LLM's tokens were already charged with its completion, so a tool call
   is charged only to the resources that it used, e.g. a plugin and its connection, or an MCPClient, for their usage
   reports. A :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` row says which resource answered the call
   and which of the LLM's messages made it, so that a person's feedback on an answer can be traced to the tools behind
   it. This row is separate from the journal, which keeps the whole prompt's request and response
   (:meth:`~ToolCallsMixin.handle_tool_called`, :meth:`~ToolCallsMixin.handle_plugin_called`).

Signals mark the start and end of each call, for the chat's progress messages.

What happens before a call reaches this module, e.g. the arguments Guardrails, or a call that waits for the person to
allow it, is in :mod:`~.confirmations`.
"""

from typing import Callable, Optional

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    ChatCompletionMessageToolCallUnion,
)

from smarter.apps.backoffice.harness.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.backoffice.harness.signals import (
    TOOL_REFUSED_BUDGET,
    TOOL_REFUSED_NOT_OFFERED,
    TOOL_REFUSED_WITHDRAWN,
    chat_plugin_called,
    chat_tool_called,
    llm_tool_refused,
    llm_tool_requested,
    llm_tool_responded,
)
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.runner import ToolCallLabel, labeled_tool_calls
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.tasks.queue import (
    queue_create_prompt_plugin_usage,
    queue_create_prompt_tool_call_history,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    calling_message_id,
    tool_result_message,
)
from smarter.apps.core.account.models import (
    ChargeTypes,
)
from smarter.common.exceptions import (
    SmarterConfigurationError,
    SmarterValueError,
)
from smarter.common.utils import mask_identifier
from smarter.lib import json, logging
from smarter.lib.logging.redis_log_handler import request_id_context
from smarter.lib.openai.messages import tool_message
from smarter.lib.typing import SmarterDictType

from .caching import (
    PromptCacheMixin,
)
from .const import (
    should_log,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ToolCallsMixin(PromptCacheMixin):
    """
    Answer each of the LLM's tool calls with the plugin, MCP server, extension or Vectorsearch that it names.

    A tool call is refused when a budget forbids charges to its plugin or MCP server. Each call is
    charged to the resources that it used, and recorded. See :meth:`process_tool_call`.
    """

    harness: Callable[..., SmarterChatCompletionResponseType]
    """
    The prompt's entry point, which this mixin's signals name as their sender.

    The class that uses this mixin defines it, as
    :meth:`~smarter.apps.backoffice.harness.harness.SmarterHarness.harness`.
    """

    def handle_tool_called(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        function_name: str,
        function_args: str,
        extra_resource_locators: Optional[list[str]] = None,
        tool_call_id: str = "",
        plugin: Optional[PluginBase] = None,
        output: str = "",
    ) -> None:
        """
        Charge and record a tool call that has run, and send the ``chat_tool_called`` signal.

        The call is charged to the resources that it used. The LLM's tokens aren't charged again, since they were
        charged with its completion. A Celery task saves the record, a
        :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` row.

        :param function_name: The function that the LLM called, e.g. ``ext_weather_get_weather``.
        :param function_args: The arguments of the call.
        :param extra_resource_locators: The record locators of the resources that the call used, e.g. an MCPClient. The
            first is recorded as the one that answered, unless a plugin did.
        :param tool_call_id: The id of the tool call, by which the LLM's message that made it is found.
        :param plugin: The plugin that answered the call, if any.
        :param output: The tool's result, as the LLM receives it.
        """
        logger.debug("%s", function_name)
        request = self.first_iteration[_InternalKeys.REQUEST_KEY]
        response = self.first_iteration[_InternalKeys.RESPONSE_KEY]
        chat_tool_called.send(
            sender=self.harness,
            prompt=self.prompt,
            plugin=None,
            function_name=function_name,
            function_args=function_args,
            request=request,
            response=response,
        )
        # the model call's tokens were charged to the provider, the llmclient, the user and the account
        # as its completion. The tool's charge goes to the tool's own resources, e.g. an MCPClient,
        # so that those tokens are counted once for each resource.
        resource_locators = list(extra_resource_locators or [])
        if resource_locators:
            self._create_charge_by_type(resource_locators, ChargeTypes.TOOL.value, charge_user=False)
        # the record says which resource answered the call, and which of the LLM's messages made it, so that a
        # person's feedback on the answer can be traced to the tools and the arguments that it came from.
        answered_by = ""
        if plugin is not None:
            answered_by = str(plugin.plugin_meta.record_locator)  # type: ignore[union-attr]
        elif resource_locators:
            answered_by = resource_locators[0]
        if self.prompt is None:
            return
        queue_create_prompt_tool_call_history(
            self.prompt.pk,
            None,
            function_name,
            function_args,
            request,
            response,
            message_id=calling_message_id(self.messages or [], tool_call_id),
            resource_locator=answered_by,
            output=output,
        )

    def handle_plugin_called(self, plugin: PluginBase) -> None:
        """
        Charge and record a tool call that a plugin answered, and send the ``chat_plugin_called`` signal.

        The call is charged to the plugin, and to its connection if it has one, as an SqlPlugin and an ApiPlugin do.

        :param plugin: The plugin.
        """
        chat_plugin_called.send(
            sender=self.harness,
            prompt=self.prompt,
            plugin=plugin,
            input_text=self.input_text,
        )
        # the model call's tokens were charged to the provider, the llmclient, the user and the account
        # as its completion. The plugin's charge goes to the plugin and its connection only, so that
        # those tokens are counted once for each resource.
        resource_locators = [plugin.plugin_meta.record_locator]  # type: ignore[union-attr]
        if plugin.plugin_data and hasattr(plugin.plugin_data, "connection"):
            resource_locators.append(plugin.plugin_data.connection.record_locator)  # type: ignore[union-attr]

        self._create_charge_by_type(resource_locators, ChargeTypes.PLUGIN.value, charge_user=False)
        if self.prompt is None:
            logger.warning("Prompt is required to create a prompt plugin usage record.")
            return
        queue_create_prompt_plugin_usage(self.prompt.pk, plugin.id, self.input_text)

    def process_tool_call(self, tool_call: ChatCompletionMessageToolCallUnion):
        """
        Answer one of the LLM's tool calls, and add the result to the thread.

        The module's docstring lists the steps. A call that a budget forbids is answered too, with a refusal that the
        LLM can explain to the person.

        :param tool_call: The LLM's tool call.
        :raises SmarterValueError: If the call isn't of a function, or the prompt's list of tool calls is missing.
        :raises SmarterConfigurationError: If no toolkit offered the function in this prompt.
        """
        logger.debug("called")
        if not isinstance(tool_call, ChatCompletionMessageToolCall):
            raise SmarterValueError(
                f"{self.formatted_class_name}: tool_call must be a ChatCompletionMessageToolCall, got {type(tool_call)}. This is a bug."
            )
        tool_name = self.tool_display_name(tool_call.function.name)
        llm_tool_requested.send(
            sender=self.process_tool_call, prompt=self.prompt, tool_call=tool_call.model_dump(), tool_name=tool_name
        )
        if not tool_call:
            raise SmarterValueError(f"{self.formatted_class_name}: tool_call is required")
        serialized_tool_call: SmarterDictType = {}
        function_name = tool_call.function.name
        if not self.is_offered(function_name):
            llm_tool_refused.send(
                sender=self.process_tool_call,
                prompt=self.prompt,
                function_name=function_name,
                reason=TOOL_REFUSED_NOT_OFFERED,
            )
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: function '{function_name}' was not offered in this prompt. "
                f"Offered: {sorted(self.offered_functions)}"
            )

        function_args = json.loads(tool_call.function.arguments)
        serialized_tool_call["function_name"] = function_name
        serialized_tool_call["function_args"] = function_args
        self.append_message_tool_called(tool_call=tool_call, tool_name=tool_name)

        if self.is_withdrawn(function_name):
            # its toolkit refuses the call, and tells the LLM why.
            llm_tool_refused.send(
                sender=self.process_tool_call,
                prompt=self.prompt,
                function_name=function_name,
                reason=TOOL_REFUSED_WITHDRAWN,
            )

        budget_refusal = self.tool_budget_refusal(function_name)
        if budget_refusal is not None:
            llm_tool_refused.send(
                sender=self.process_tool_call,
                prompt=self.prompt,
                function_name=function_name,
                reason=TOOL_REFUSED_BUDGET,
            )
        # the tool worker's log says which tool, LLMClient and session each call was for.
        with labeled_tool_calls(self.tool_call_label(tool_name)):
            result = self.answer_tool_call(function_name, function_args, budget_refusal)
            # the record names the resource that answered the call, e.g. its MCPClient or plugin.
            serialized_tool_call.update(result.record)
            if result.plugin is not None:
                self.handle_plugin_called(plugin=result.plugin)
        function_response = result.output
        if budget_refusal is not None or not self.tool_call_is_cacheable(function_name, result):
            # the prompt used something that may change, so its answer is not cached.
            self.prompt_cacheable = False
        if not isinstance(function_response, str):
            # a tool message's content is text, so any other JSON value, e.g. an extension
            # tool's number, is sent as its JSON.
            function_response = json.dumps(function_response)
        # what a tool returns may carry instructions meant for the LLM, so the tool guardrails screen it first.
        result_message = tool_message(function_response, tool_call_id=tool_call.id)
        function_response = self.handle_tool_guardrails(tool_name, result_message)
        self.append_message(tool_result_message(function_response, tool_call_id=tool_call.id, name=function_name))
        if not isinstance(self.serialized_tool_calls, list):
            raise SmarterValueError(
                f"{self.formatted_class_name}: serialized_tool_calls must be a list, got {type(self.serialized_tool_calls)}"
            )
        self.serialized_tool_calls.append(serialized_tool_call)
        self.handle_tool_called(
            function_name=function_name,
            function_args=function_args,
            extra_resource_locators=result.resource_locators,
            tool_call_id=tool_call.id,
            plugin=result.plugin,
            output=function_response,
        )
        llm_tool_responded.send(
            sender=self.process_tool_call,
            prompt=self.prompt,
            tool_call=tool_call.model_dump(),
            tool_response=function_response,
            tool_name=tool_name,
        )

    def answer_tool_call(
        self, function_name: str, function_args: SmarterDictType, budget_refusal: Optional[str]
    ) -> ToolCallAnswer:
        """
        Answer a tool call with the toolkit that owns its function, or with a budget's refusal.

        :param function_name: The function that the LLM called.
        :param function_args: The function's arguments.
        :param budget_refusal: The tool response that tells the LLM why a budget forbids the call, or None.
        :returns: The answer: the tool's result for the LLM, the resources that it used, what the call's record says
            about them, and the plugin that answered it, if one did.
        :raises SmarterConfigurationError: If no toolkit owns the function, or its plugin cannot run.
        """
        if budget_refusal is not None:
            # a budget forbids charges to the plugin or MCP server, so the LLM is told why instead.
            return ToolCallAnswer(output=budget_refusal)
        dispatcher = self.tool_dispatcher()
        return dispatcher.answer(function_name, function_args)

    def tool_call_label(self, tool_name: str) -> ToolCallLabel:
        """
        Return the label of the tool calls that one of the LLM's tool calls makes, for the tool worker's log.

        Names and ids only: the chat session's key is masked, since anyone who holds it can continue the
        conversation.

        :param tool_name: The tool's name, as users know it (:meth:`tool_display_name`).
        :returns: The label.
        """
        llmclient_description = None
        session = None
        prompt = self.prompt if isinstance(self.prompt, Prompt) else None
        if prompt is not None:
            llmclient = prompt.llmclient
            if llmclient is not None:
                llmclient_description = f"{llmclient.name} ({llmclient.pk})"
            if prompt.session_key:
                session = mask_identifier(prompt.session_key)
        request_id = request_id_context.get()
        # a label is for the log only, so it never stops a tool call: the name is taken as text.
        tool = str(tool_name)
        label = ToolCallLabel(
            tool=tool,
            llmclient=llmclient_description,
            session=session,
            request_id=request_id,
        )
        return label

    def tool_budget_refusal(self, function_name: str) -> Optional[str]:
        """
        Return why a budget forbids a tool call, if one does.

        The budgets are those of the resource that the call would use, e.g. its plugin or MCPClient, which the
        function's toolkit names. See :meth:`~.base.tools.ToolCallDispatcher.budget_refusal`.

        :param function_name: The function that the LLM called.
        :returns: The text that the LLM is given in place of a result, or None if the tool may run.
        """
        dispatcher = self.tool_dispatcher()
        return dispatcher.budget_refusal(function_name, self.__class__.__name__)
