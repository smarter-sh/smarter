"""
Run the tools that the LLM calls, give it their results, and charge each call and save a row for it.

When the LLM wants a tool, its response carries a tool call instead of an answer: the function's name, e.g.
``smarter_plugin_0000000016``, and its arguments as JSON. The harness must answer every tool call with a ``tool``
message before it sends the conversation back, or the provider refuses it. This module answers one call at a time,
in :meth:`ToolCallsMixin.process_tool_call`, which does these steps in order:

1. **Check that the function was offered** in this prompt (``available_functions``). A name that wasn't is a bug, and
   raises.
2. **Check the budgets.** A budget that forbids charges to the call's plugin or MCP server answers the call with a
   refusal that the LLM can explain to the person (:meth:`~ToolCallsMixin.tool_budget_refusal`).
3. **Run the call** with whatever owns the function (:meth:`~ToolCallsMixin._run_tool_call`):

   - an **Extension**'s tool, through the extension toolkit (names start with ``ext_``);
   - an **MCP server**'s tool, through the MCP toolkit;
   - a tool that **Smarter answers itself**: a Vectorsearch's search, an order's cart, or memory's
     (:meth:`~ToolCallsMixin.is_smarter_tool`);
   - a **plugin**'s tool, e.g. a SqlPlugin or an ApiPlugin, whose name ends with the plugin's id.

4. **Decide whether the prompt's answer can still be cached.** A tool whose result may change, or that writes,
   makes it uncacheable (:meth:`~.caching.PromptCacheMixin.tool_call_is_cacheable`).
5. **Screen the result with the tool Guardrails**, because a web page or an api's answer may carry instructions
   written to steer the LLM, then add it to the thread as the ``tool`` message that answers the call.
6. **Charge the call, and save a row for it.** The LLM's tokens were already charged with its completion, so a tool call is
   charged only to the resources that it used, e.g. a plugin and its connection, or an MCPClient, for their usage
   reports. A :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` row says which resource answered the
   call and which of the LLM's messages made it, so that a person's feedback on an answer can be traced to the tools
   behind it. This row is separate from the journal, which keeps the whole prompt's request and response (:meth:`~ToolCallsMixin.handle_tool_called`,
   :meth:`~ToolCallsMixin.handle_plugin_called`).

Signals mark the start and end of each call, for the chat's progress messages.

What happens before a call reaches this module, e.g. the arguments Guardrails, or a call that waits for the person to
allow it, is in :mod:`~.confirmations`.
"""

from typing import Callable, Optional, Union

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    ChatCompletionMessageToolCallUnion,
)
from pydantic import JsonValue

from smarter.apps.backoffice.llmtool.manifest.controller import PluginController
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase
from smarter.apps.backoffice.llmtool.runner import ToolCallLabel, labeled_tool_calls
from smarter.apps.backoffice.llmtool.serializers import PluginMetaSerializer
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_requested,
    llm_tool_responded,
)
from smarter.apps.backoffice.prompt.signals import (
    chat_plugin_called,
    chat_tool_called,
)
from smarter.apps.backoffice.prompt.tasks.queue import (
    queue_create_prompt_plugin_usage,
    queue_create_prompt_tool_call_history,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    calling_message_id,
    tool_result_message,
)
from smarter.apps.core.account.models import (
    ChargeTypes,
    SmarterBudgetExceededError,
    UserProfile,
    charge_authorization,
)
from smarter.common.conf import smarter_settings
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
    The prompt's entry point, :meth:`~.client.OpenAICompatibleHarness.harness`, which this mixin's signals name as their sender.

    The class that uses this mixin defines it.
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
        Handle a tool call by a function, an MCP server or an extension.

        example: ext_weather_get_weather()

        :param function_name: The name of the tool function called.
        :type function_name: str
        :param function_args: The arguments passed to the tool function.
        :type function_args: str
        :param extra_resource_locators: The record locators of any other resources that the tool
            call used, e.g. an MCPClient, to include in the charge.
        :type extra_resource_locators: Optional[list[str]]
        :param tool_call_id: The id of the tool call, by which the LLM's message that made it is found.
        :type tool_call_id: str
        :param plugin: The plugin that the call used, if any.
        :type plugin: Optional[PluginBase]
        :param output: What the tool returned, as the LLM receives it.
        :type output: str

        :returns: None
        :rtype: None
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
        Handle a plugin tool call.

        example: SqlPlugin, ApiPlugin, StaticPlugin etc.

        :param plugin: The plugin instance that was called.
        :type plugin: PluginBase

        :returns: None
        :rtype: None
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
        Process a tool call from the LLM.

        This method handles both built-in tool calls
        and plugin tool calls.

        :param tool_call: The tool call data from the LLM.
        :type tool_call: ChatCompletionMessageToolCallUnion

        :returns: None
        :rtype: None
        """
        logger.debug("called")
        if not isinstance(tool_call, ChatCompletionMessageToolCall):
            raise SmarterValueError(
                f"{self.formatted_class_name}: tool_call must be a ChatCompletionMessageToolCall, got {type(tool_call)}. This is a bug."
            )
        tool_name = self.tool_display_name(tool_call.function.name)
        llm_tool_requested.send(sender=self.process_tool_call, tool_call=tool_call.model_dump(), tool_name=tool_name)
        if not tool_call:
            raise SmarterValueError(f"{self.formatted_class_name}: tool_call is required")
        serialized_tool_call: SmarterDictType = {}
        function_name = tool_call.function.name
        if function_name not in self.available_functions:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: function '{function_name}' not found in available functions: {self.available_functions}"
            )

        function_args = json.loads(tool_call.function.arguments)
        serialized_tool_call["function_name"] = function_name
        serialized_tool_call["function_args"] = function_args
        self.append_message_tool_called(tool_call=tool_call, tool_name=tool_name)

        extra_resource_locators: list[str] = []
        budget_refusal = self.tool_budget_refusal(function_name)
        # the tool worker's log says which tool, LLMClient and session each call was for.
        with labeled_tool_calls(self.tool_call_label(tool_name)):
            function_response, plugin = self._run_tool_call(
                function_name, function_args, serialized_tool_call, extra_resource_locators, budget_refusal
            )
        if budget_refusal is not None or not self.tool_call_is_cacheable(function_name, function_response, plugin):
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
            extra_resource_locators=extra_resource_locators,
            tool_call_id=tool_call.id,
            plugin=plugin,
            output=function_response,
        )
        llm_tool_responded.send(
            sender=self.process_tool_call,
            tool_call=tool_call.model_dump(),
            tool_response=function_response,
            tool_name=tool_name,
        )

    def _run_tool_call(
        self,
        function_name: str,
        function_args: SmarterDictType,
        serialized_tool_call: SmarterDictType,
        extra_resource_locators: list[str],
        budget_refusal: Optional[str],
    ) -> tuple[JsonValue, Optional[PluginBase]]:
        """
        Run a tool call with whichever toolkit or plugin has its function, or answer it with a budget's refusal.

        :param function_name: The function that the LLM called.
        :param function_args: The function's arguments.
        :param serialized_tool_call: The tool call's record, to which the resource that answered it is added.
        :param extra_resource_locators: The resources that the tool call used, to which this adds.
        :param budget_refusal: The tool response that tells the LLM why a budget forbids the call, or None.
        :returns: The tool's result, for the LLM, and the plugin that answered it, or None if no plugin did.
        :raises SmarterConfigurationError: If no toolkit or plugin has the function, or its plugin cannot run.
        """
        if budget_refusal is not None:
            # a budget forbids charges to the plugin or MCP server, so the LLM is told why instead.
            return budget_refusal, None
        if self.extension_toolkit is not None and self.extension_toolkit.is_extension_function(function_name):
            function_response = self._call_extension_tool(
                function_name, function_args, serialized_tool_call, extra_resource_locators
            )
            return function_response, None
        if self.mcp_toolkit is not None and self.mcp_toolkit.is_mcp_function(function_name):
            function_response = self._call_mcp_tool(
                function_name, function_args, serialized_tool_call, extra_resource_locators
            )
            return function_response, None
        if self.is_smarter_tool(function_name):
            function_response = self.call_smarter_tool(
                function_name, function_args, serialized_tool_call, extra_resource_locators
            )
            return function_response, None
        if function_name.startswith(smarter_settings.function_calling_identifier_prefix):
            plugin = self._get_called_plugin(function_name)
            plugin.params = function_args
            function_response = plugin.tool_call_fetch_plugin_response(function_args)
            serialized_tool_call[_InternalKeys.SMARTER_PLUGIN_KEY] = PluginMetaSerializer(plugin.plugin_meta).data
            self.handle_plugin_called(plugin=plugin)
            return function_response, plugin
        raise SmarterConfigurationError(
            f"{self.formatted_class_name}: function '{function_name}' not recognized. Available functions: {self.available_functions}"
        )

    def _call_extension_tool(
        self,
        function_name: str,
        function_args: SmarterDictType,
        serialized_tool_call: SmarterDictType,
        extra_resource_locators: list[str],
    ) -> JsonValue:
        """
        Run an Extension's tool call, and record which Extension answered it.

        :param function_name: The function that the LLM called, an Extension tool's.
        :param function_args: The function's arguments.
        :param serialized_tool_call: The tool call's record, to which the Extension is added.
        :param extra_resource_locators: The resources that the tool call used, to which the Extension's
            record locator is added.
        :returns: The tool's result, for the LLM.
        """
        if self.extension_toolkit is None:
            return None
        extension = self.extension_toolkit.extension_for(function_name)
        function_response = self.extension_toolkit.call(function_name, function_args)
        if extension is not None:
            serialized_tool_call[_InternalKeys.SMARTER_EXTENSION_KEY] = {
                "id": extension.pk,
                "slug": extension.slug,
                "version": extension.installed_version.version if extension.installed_version else None,
                "tool": self.extension_toolkit.tool_name_for(function_name),
            }
            # charged to the extension, as an MCPClient's call is, for its usage reports.
            extra_resource_locators.append(extension.record_locator)
        return function_response

    def _call_mcp_tool(
        self,
        function_name: str,
        function_args: SmarterDictType,
        serialized_tool_call: SmarterDictType,
        extra_resource_locators: list[str],
    ) -> JsonValue:
        """
        Run an MCP server's tool call, and record which MCPClient answered it.

        :param function_name: The function that the LLM called, an MCP tool's.
        :param function_args: The function's arguments.
        :param serialized_tool_call: The tool call's record, to which the MCPClient is added.
        :param extra_resource_locators: The resources that the tool call used, to which the MCPClient's
            record locator is added.
        :returns: The tool's result, for the LLM.
        """
        if self.mcp_toolkit is None:
            return None
        mcpclient = self.mcp_toolkit.mcpclient_for(function_name)
        function_response = self.mcp_toolkit.call(function_name, function_args)
        if mcpclient is not None:
            serialized_tool_call[_InternalKeys.SMARTER_MCPCLIENT_KEY] = {
                "id": mcpclient.id,  # type: ignore[attr-defined]
                "name": mcpclient.name,
                "tool": self.mcp_toolkit.functions[function_name].tool_name,
            }
            extra_resource_locators.append(mcpclient.record_locator)
        return function_response

    def _get_called_plugin(self, function_name: str) -> PluginBase:
        """
        Return the plugin whose function the LLM called.

        :param function_name: The function that the LLM called, a plugin's, which ends with ``_<plugin id>``.
        :returns: The plugin.
        :raises SmarterConfigurationError: If the plugin does not exist or cannot be initialized, or the
            account or user profile is not set.
        """
        # rsplit("_", 1) splits the function's name at its last underscore only, and [-1] is the part
        # after it, the plugin's id, e.g. 16 in smarter_plugin_0000000016.
        plugin_id = int(function_name.rsplit("_", 1)[-1])
        try:
            plugin_meta = PluginMeta.get_cached_object(pk=plugin_id)
        except PluginMeta.DoesNotExist as e:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: plugin with id {plugin_id} not found. This is a bug."
            ) from e

        if not self.account:
            raise SmarterConfigurationError(f"{self.formatted_class_name}: account is required to handle plugin calls.")
        if not self.user_profile:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: user_profile is required to handle plugin calls."
            )
        if not isinstance(self.user_profile, UserProfile):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: user_profile must be an instance of UserProfile, got {type(self.user_profile)}. This is a bug."
            )
        plugin_controller = PluginController(
            user_profile=self.user_profile,
            plugin_meta=plugin_meta,
        )
        if not plugin_controller or not plugin_controller.plugin:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: plugin with id {plugin_id} not found or not initialized."
            )
        plugin = plugin_controller.plugin
        return plugin

    def is_smarter_tool(self, function_name: str) -> bool:
        """
        Return whether a function is one of the tools that Smarter answers itself: a Vectorsearch's, an order's cart's, or memory's.

        :param function_name: The function that the LLM called.
        :returns: True if the prompt's Vectorsearch, cart or memory toolkit has it.
        """
        if self.vectorsearch_toolkit is not None and self.vectorsearch_toolkit.is_vectorsearch_function(function_name):
            return True
        if self.cart_toolkit is not None and self.cart_toolkit.is_cart_function(function_name):
            return True
        if self.memory_toolkit is not None and self.memory_toolkit.is_memory_function(function_name):
            return True
        return False

    def call_smarter_tool(
        self,
        function_name: str,
        function_args: SmarterDictType,
        serialized_tool_call: SmarterDictType,
        extra_resource_locators: list[str],
    ) -> JsonValue:
        """
        Run a call of one of the tools that Smarter answers itself, and record which resource answered it.

        A Vectorsearch's call is charged to the Vectorsearch (see :meth:`call_vectorsearch_tool`), and a cart's call to
        the order's Catalog, so that its usage reports count the calls that its carts took. A memory tool's call uses
        no resource.

        :param function_name: The function that the LLM called: see :meth:`is_smarter_tool`.
        :param function_args: The function's arguments.
        :param serialized_tool_call: The tool call's record, to which a Vectorsearch is added.
        :param extra_resource_locators: The resources that the tool call used, to which this adds.
        :returns: The tool's result, for the LLM.
        """
        if self.cart_toolkit is not None and self.cart_toolkit.is_cart_function(function_name):
            extra_resource_locators.append(self.cart_toolkit.catalog.record_locator)
            return self.cart_toolkit.call(function_name, function_args)
        if self.memory_toolkit is not None and self.memory_toolkit.is_memory_function(function_name):
            return self.memory_toolkit.call(function_name, function_args)
        return self.call_vectorsearch_tool(function_name, function_args, serialized_tool_call, extra_resource_locators)

    def call_vectorsearch_tool(
        self,
        function_name: str,
        function_args: SmarterDictType,
        serialized_tool_call: SmarterDictType,
        extra_resource_locators: list[str],
    ) -> JsonValue:
        """
        Run a Vectorsearch tool call, and record which Vectorsearch answered it.

        :param function_name: The function name that the LLM called, a Vectorsearch tool's.
        :param function_args: The function's arguments, with the LLM's ``query``.
        :param serialized_tool_call: The tool call's record, to which the Vectorsearch is added.
        :param extra_resource_locators: The resources that the tool call used, to which the
            Vectorsearch's record locator is added.
        :returns: The search's results, or an error, for the LLM.
        """
        if self.vectorsearch_toolkit is None:
            return None
        function_response = self.vectorsearch_toolkit.call(function_name, function_args)
        vectorsearch = self.vectorsearch_toolkit.vectorsearch_for(function_name)
        if vectorsearch is not None:
            serialized_tool_call[_InternalKeys.SMARTER_VECTORSEARCH_KEY] = {
                "id": vectorsearch.pk,
                "name": vectorsearch.name,
                "vectorstore": vectorsearch.vectorstore.name,
            }
            extra_resource_locators.append(vectorsearch.record_locator)
        return function_response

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
        Check the budget of the plugin or MCP server that a tool call would use.

        :returns: The tool response that tells the LLM why the tool cannot be used, or None if it can.
        """
        resource: Union[MCPClient, PluginMeta, None] = None
        if self.mcp_toolkit is not None and self.mcp_toolkit.is_mcp_function(function_name):
            resource = self.mcp_toolkit.mcpclient_for(function_name)
        elif function_name.startswith(smarter_settings.function_calling_identifier_prefix):
            try:
                resource = PluginMeta.get_cached_object(pk=int(function_name.rsplit("_", 1)[-1]))
            except (PluginMeta.DoesNotExist, ValueError):
                return None
        if resource is None:
            return None
        try:
            charge_authorization(resource.record_locator, self.__class__.__name__)
        except SmarterBudgetExceededError as e:
            return json.dumps({"error": "budget_exceeded", "message": e.message})
        return None
