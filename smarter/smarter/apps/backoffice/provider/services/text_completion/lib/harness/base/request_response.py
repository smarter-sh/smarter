# pylint: disable=W0602
"""
Build each request that a prompt sends to the LLM, and handle each response that comes back.

**Requests.** A prompt sends its first request with the conversation and the tools that the LLM may call
(:meth:`RequestResponseMixin.prep_first_request`), and, after each round of tool calls, a second one with their
results (:meth:`RequestResponseMixin.prep_second_request`). Each request's messages are the thread without Smarter's
own messages (:func:`~.messages.provider_messages`), and its system prompt gets what Smarter knows about the visitor:
their profile and the facts that the LLMClient remembers about them. In sandbox mode, each tool that a request offers
is also shown to the prompt engineer as a note.

**Responses.** Each response is charged (:mod:`.charges`), added to the thread, and recorded for the journal and the
``chat_response`` signal (:meth:`RequestResponseMixin.handle_response`). A provider's error is added to the thread as
a Smarter error, which the chat displays.

:meth:`RequestResponseMixin.provider_request` returns the whole request body, in the Provider's own api format
(:meth:`~.api.ProviderApi.request_body`), which the workbench lets the prompt engineer download.
"""

import ast
import re
import traceback
from typing import Callable, Optional, Union

from openai.types.chat import ChatCompletionMessageParam
from openai.types.chat.chat_completion import ChatCompletion
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from pydantic import TypeAdapter

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiAnthropicRequest,
    PromptChatApiExperimentVariant,
    PromptChatApiProviderRequest,
    PromptChatApiProviderRequestBody,
)
from smarter.apps.backoffice.prompt.signals import (
    chat_request,
    chat_response,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    is_marked,
    is_new,
)
from smarter.apps.backoffice.visitor.memories import (
    current_visitor_memories,
    memories_summary,
)
from smarter.apps.backoffice.visitor.personalization import (
    current_visitor_profile,
    profile_summary,
)
from smarter.apps.core.account.models import (
    ChargeTypes,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import (
    SmarterConfigurationError,
    SmarterIlligalInvocationError,
    SmarterValueError,
)
from smarter.lib import json, logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message_of
from smarter.lib.openai.model_quirks import apply_model_quirks
from smarter.lib.typing import SmarterDictType

from .const import (
    OPENAI_TOOL_CHOICE,
    should_log,
)
from .messages import (
    add_markdown_system_prompt,
    add_to_system_prompt,
    provider_messages,
)
from .toolkits import (
    ToolkitsMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


PROVIDER_REQUEST_BODY: TypeAdapter[Union[PromptChatApiProviderRequest, PromptChatApiAnthropicRequest]] = TypeAdapter(
    PromptChatApiProviderRequestBody
)
"""Validates a provider request body as the contract's model of its api: OpenAI's Chat Completions or Anthropic's Messages."""


class RequestResponseMixin(ToolkitsMixin):
    """
    Prepare each request of a prompt, and charge, record and format the LLM's responses.

    The request's messages are the conversation's history without Smarter's own messages and
    fields. See :attr:`openai_messages` and :func:`provider_messages`.
    """

    harness: Callable[..., SmarterChatCompletionResponseType]
    """
    The prompt's entry point, :meth:`~.client.SmarterHarness.harness`, which this mixin's signals name as their sender.

    The class that uses this mixin defines it.
    """

    @property
    def openai_messages(self) -> list[ChatCompletionMessageParam]:
        """
        Return a sanitized list of messages compatible with OpenAI's prompt completion API.

        This property processes the internal message list, removing Smarter-specific annotations
        (such as metadata about tool calls and interim completion token charges) to ensure that
        only valid OpenAI message fields are included. This is essential for avoiding API errors
        related to unexpected or extraneous fields.

        :returns: The messages, as OpenAI's API takes them.
        :rtype: list[ChatCompletionMessageParam]

        :raises SmarterValueError: If the internal message list is not a list.

        Example::

            [
                {
                    "role": "assistant",
                    "content": "Welcome to Smarter!",
                    "tool_calls": [
                        {
                            "id": "call_ABC123",
                            "type": "function",
                            "function": {
                                "name": "smarter_plugin_0000000045",
                                "arguments": "{\"description\":\"AI\"}"
                            }
                        }
                    ]
                },
                {
                    "role": "tool",
                    "name": "smarter_plugin_0000000045",
                    "content": "SqlPlugin stackademy_sql response: ...",
                    "tool_call_id": "call_ABC123"
                }
            ]

        .. important::

            - OpenAI expects that every assistant message with a ``tool_calls`` field is immediately followed by a corresponding ``tool`` message for each ``tool_call_id``. Failure to do so will result in an API error.

            - If you include Smarter-specific fields (such as ``smarter_is_new``) in the message list, OpenAI's API may reject the request.

            - On the first iteration, tool call responses are excluded from the message list to comply with OpenAI's requirements.

        .. seealso::

            - https://developers.openai.com/api/reference/overview/prompt/create
        """
        if not isinstance(self.messages, list):
            raise SmarterValueError(f"{self.formatted_class_name}: messages must be a list, got {type(self.messages)}")
        # a copy of the list, so that the visitor's profile and facts are added to this request only, never to the history.
        messages = list(self.messages)
        summary = self.visitor_profile_summary()
        if summary is not None:
            messages = add_to_system_prompt(messages, summary)
        facts = self.visitor_memories_summary()
        if facts is not None:
            messages = add_to_system_prompt(messages, facts)
        return provider_messages(messages)

    def visitor_profile_summary(self) -> Optional[str]:
        """
        Return the summary of the visitor's profile that this request's system prompt gets, if any.

        The LLMClient api view loads the profile of the visitor whom the session names, if they agreed to one. See
        :mod:`smarter.apps.backoffice.visitor.personalization`. The summary is left out while :meth:`personalization_paused`, e.g.
        during an Interview, whose questions are the same for everyone.

        :returns: The summary, or None for a prompt that profiles nobody, a profile that has learned nothing yet, or a
            prompt whose personalization is paused.
        """
        profile = current_visitor_profile()
        if profile is None:
            return None
        if self.personalization_paused():
            return None
        summary = profile_summary(profile)
        return summary

    def visitor_memories_summary(self) -> Optional[str]:
        """
        Return the facts about the visitor that this request's system prompt gets, if any.

        The LLMClient api view loads the facts that the LLMClient remembers about the visitor whom the session names,
        if they agreed to it. See :mod:`smarter.apps.backoffice.visitor.memories`. They are left out while
        :meth:`personalization_paused`, e.g. during an Interview.

        :returns: The facts, or None for a prompt that remembers nobody, a visitor without facts, or a prompt whose
            personalization is paused.
        """
        memories = current_visitor_memories()
        if memories is None:
            return None
        if self.personalization_paused():
            return None
        summary = memories_summary(memories)
        return summary

    @staticmethod
    def add_markdown_system_prompt(messages: list[SmarterThreadMessage]) -> list[SmarterThreadMessage]:
        """
        Tell the LLM that its responses may use Markdown.

        See :func:`add_markdown_system_prompt`.

        :param messages: The request's messages.
        :type messages: list[SmarterThreadMessage]

        :returns: The request's messages, with the Markdown instructions.
        :rtype: list[SmarterThreadMessage]
        """
        return add_markdown_system_prompt(messages)

    @property
    def new_messages(self) -> list[SmarterThreadMessage]:
        """
        Return a list of messages that are marked as new.

        This property filters the internal message list to return only those messages
        that have the 'smarter_is_new' flag set to True. A thread in which a message has no flag
        can't say which are new, so every message is returned, and the error is logged.

        :returns: A list of new messages.
        :rtype: list[SmarterThreadMessage]
        """
        if self.messages is None:
            return []
        unmarked = [message for message in self.messages if not is_marked(message)]
        if unmarked:
            logger.error("'%s' key not found in %s message(s)", OpenAIMessageKeys.SMARTER_IS_NEW_KEY, len(unmarked))
            return self.messages
        new = [message for message in self.messages if is_new(message)]
        return new

    def prep_first_request(self):
        """
        Prepare the first request for the prompt completion.

        This is called
        at the beginning of the prompt completion process.

        :raises SmarterValueError: If the messages are not a list, or if tool definitions are invalid.

        :returns: None
        :rtype: None
        """
        logger.debug("called")
        # ensure that all message history is marked as not new
        if isinstance(self.messages, list):
            self.messages = self.messages_set_is_new(self.messages, is_new=False)
        tool_choice = OPENAI_TOOL_CHOICE
        self.first_iteration[_InternalKeys.REQUEST_KEY] = {
            _InternalKeys.API_URL: self.base_url,
            _InternalKeys.API_KEY: self.mask_string(self.api_key),
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: self.openai_messages,
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
            _InternalKeys.TOOLS_KEY: self.tools,
        }
        reasoning_effort = getattr(self, "reasoning_effort", None)
        if reasoning_effort:
            # pylint: disable=E1137
            self.first_iteration[_InternalKeys.REQUEST_KEY][_InternalKeys.REASONING_EFFORT_KEY] = reasoning_effort

        # create a Smarter UI message with the established configuration
        content = f"Prompt configuration: llm={self.provider_name}, url={self.url} api_key={self.mask_string(self.api_key)} model={self.model}, temperature={self.temperature}, max_completion_tokens={self.max_completion_tokens}"
        if reasoning_effort:
            content = content + f", reasoning_effort={reasoning_effort}"
        if self.tools:
            content = content + f", tool_choice={tool_choice}."
        self.append_note(content)

        if self.tools:
            # this is necessary because of this 400 response in cases where
            # tool_choice is set but not tools are provided:
            # 'Error code: 400 - Invalid value 'tool_choice' is only allowed when 'tools' are specified."
            #
            # pylint: disable=E1137
            self.first_iteration[_InternalKeys.REQUEST_KEY][_InternalKeys.TOOL_CHOICE] = tool_choice

            # for any tools that are included in the request, add Smarter UI messages for each tool
            for tool in self.tools:
                self._append_tool_note(tool)

        # send a prompt completion request signal. this triggers a variety of db records to be created
        # asynchronously in the background via Celery tasks.
        chat_request.send(
            sender=self.harness,
            prompt=self.prompt,
            iteration=self.iteration,
            data=self.first_iteration[_InternalKeys.REQUEST_KEY],
        )

    def _append_tool_note(self, tool: SmarterDictType) -> None:
        """
        Append a Smarter UI message that presents one tool of the request: its name, inputs, description and definition.

        :param tool: The tool's definition, as the request sends it to the LLM.
        :raises SmarterValueError: If the definition of the tool's type is not a dictionary.
        """
        tool_type = tool.get("type")
        if not tool_type:
            logger.warning(
                "tool type is required in tool definition: %s. This is a bug",
                tool,
            )
        this_tool = tool.get(tool_type) if tool_type else {}
        if not isinstance(this_tool, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: tool definition for tool type '{tool_type}' must be a dictionary. Got {type(this_tool)}. Tool definition: {tool}"
            )
        tool_name = this_tool.get("name")
        if not tool_name:
            logger.warning(
                "tool name is required in tool definition: %s. This is a bug",
                tool,
            )
        tool_description = this_tool.get("description")
        if not tool_description:
            logger.warning(
                "tool description is required in tool definition: %s. This is a bug",
                tool,
            )
        inputs_text = self._tool_inputs_text(this_tool)
        # the tool's name as users know it, e.g. a plugin's name rather than its symbolic function
        # name, smarter_plugin_0000000016. The definition below has the function name the LLM sees.
        display_name = self.tool_display_name(tool_name) if tool_name else tool_name
        content = f"Tool presented: {display_name}({inputs_text}) - {tool_description} "
        content = content + f"\n\nTool definition:\n--------------------\n{json.dumps(tool, indent=4)}"
        self.append_note(content)

    @staticmethod
    def _tool_inputs_text(this_tool: SmarterDictType) -> str:
        """
        Return a tool's parameters as text: each one's name, and its description or its allowed values.

        :param this_tool: The definition of the tool's function, whose ``parameters`` are a JSON Schema.
        :returns: The parameters, separated by commas, e.g. ``city: The city's name, unit: celsius, fahrenheit``.
        """
        tool_parameters = this_tool.get("parameters", {}).get("properties", {})
        inputs = []
        for parameter, details in tool_parameters.items():
            if "description" in details:
                inputs.append(f"{parameter}: {details['description']}")
            elif "enum" in details:
                inputs.append(f"{parameter}: {', '.join(details['enum'])}")

        inputs_text = ", ".join(inputs)
        return inputs_text

    def prep_second_request(self):
        """
        Prepare the second request for the prompt completion.

        This is called
        in response to a tool call that requires a second request to the LLM.

        :returns: None
        :rtype: None
        """
        logger.debug("called.")
        if not isinstance(self.second_iteration, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: second_iteration must be a dictionary, got {type(self.second_iteration)}"
            )
        self.second_iteration[_InternalKeys.REQUEST_KEY] = {
            _InternalKeys.API_URL: self.base_url,
            _InternalKeys.API_KEY: self.mask_string(self.api_key),
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: self.openai_messages,
        }
        chat_request.send(
            sender=self.harness,
            prompt=self.prompt,
            iteration=self.iteration,
            data=self.second_iteration[_InternalKeys.REQUEST_KEY],
        )

    def append_openai_response(self, response: ChatCompletion) -> None:
        """
        Append the OpenAI-compatible response message to the internal message list.

        2025-06-20: updated to use model_dump_json() to ensure compatibility with Pydantic v2.
        2025-10-02: updated to validate that the response message is indeed a ChatCompletionMessage.

        :param response: The OpenAI-compatible prompt completion response.
        :type response: ChatCompletion

        :returns: None
        :rtype: None
        """
        logger.debug("called.")
        response_message = response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: response_message is not of the expected type ChatCompletionMessage. Received response of type {type(response_message)}. Response: {response.model_dump_json()}"
            )
        self.append_message(assistant_message_of(response_message))

    def append_openai_error_response(self, response: ChatCompletion, e: Optional[Exception] = None) -> None:
        """
        Append an error message to the internal message list based on the OpenAI response.

        :param response: The OpenAI prompt completion response containing the error.
        :type response: ChatCompletion

        :returns: None
        :rtype: None
        """

        def extract_json_objects(text) -> Optional[SmarterDictType]:
            """
            Evaluate the text to attempt to extract any JSON objects that may be present.

            This is useful for extracting json error information that might exist inside of the error messages.

            Find all curly-brace blocks (non-greedy) and attempt to parse
            them as JSON objects.

            example: a string like this:

                'Error code: 404 - {
                    'error': {
                        'message': 'The model `gpt-not-a-valid-model` does not exist or you do not have access to it.',
                        'type': 'invalid_request_error',
                        'param': None,
                        'code': 'model_not_found'
                    }
                }'
            """

            candidates = re.findall(r"{.*}", text, re.DOTALL)
            for candidate in candidates:
                try:
                    logger.debug(
                        "trying ast to parse candidate: %s",
                        candidate,
                    )
                    obj = ast.literal_eval(candidate)
                    json.dumps(obj)  # validate the json
                    return obj
                # pylint: disable=broad-except
                except Exception:
                    logger.debug(
                        "ast failed to parse candidate: %s",
                        candidate,
                    )
                    continue
            return None

        logger.debug("called.")
        response_message = response.choices[0].message
        if not isinstance(response_message, ChatCompletionMessage):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}: response_message is not of the expected type ChatCompletionMessage. Received response of type {type(response_message)}. Response: {response.model_dump_json()}"
            )
        content = str(response_message.content)
        details = content
        json_objects = extract_json_objects(content)
        if json_objects:
            # create a more nicely formatted message.
            details = f"{self.base_url} raised the following {e.__class__.__name__} exception: {json.dumps(json_objects, indent=4)}"
            provider_message = self.provider_error_text(json_objects)
            if provider_message:
                content = f"The LLM provider rejected the request: {provider_message}"
            else:
                content = details

        # The chat displays smarter_error messages in production mode too, so this one is only
        # the error. The stack trace is in the server's log, and in a debug_mode platform's
        # smarter message, which the chat displays in sandbox mode only.
        self.append_error(content)
        if smarter_settings.debug_mode:
            stack_trace = traceback.format_exc()
            details = details + f"\n\nPython Stack trace:\n--------------------\n{stack_trace}"
            self.append_note(details)

    @staticmethod
    def provider_error_text(error_object: SmarterDictType) -> Optional[str]:
        """
        The message of an LLM provider's error object, e.g. ``{'error': {'message': '...'}}``.

        :param error_object: The error object that the provider returned.
        :type error_object: SmarterDictType
        :returns: The error's message, or None if it has none.
        :rtype: Optional[str]
        """
        error = error_object.get("error")
        if not isinstance(error, dict):
            return None
        message = error.get("message")
        if not isinstance(message, str):
            return None
        if not message:
            return None
        return message

    def provider_record_locator(self) -> str:
        """
        Return the record locator of the Provider that a charge is billed to.

        :returns: The Provider's record locator.
        :rtype: str
        :raises SmarterValueError: If the Provider is not set.
        """
        if self.provider is None:
            raise SmarterValueError(f"{self.formatted_class_name}: provider is required to insert a charge.")
        return self.provider.record_locator

    def handle_response(self) -> None:
        """
        Handle internal billing, and append messages to the response for prompt completion and the billing summary.

        :returns: None
        :rtype: None
        """
        logger.debug("iteration: %s", self.iteration)

        response = self.second_response if self.iteration >= 2 else self.first_response
        if not response:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): response is required for iteration {self.iteration}, but was not set."
            )
        if not response.usage:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): response.usage is required for iteration {self.iteration}, but was not set."
            )
        self.prompt_tokens = response.usage.prompt_tokens
        self.completion_tokens = response.usage.completion_tokens
        self.total_tokens = response.usage.total_tokens
        self.reference = response.system_fingerprint

        if self.prompt is None:
            raise SmarterValueError(
                f"{self.formatted_class_name}.handle_response(): prompt is required for iteration {self.iteration}, but was not set."
            )
        resource_locators = [self.provider_record_locator(), self.prompt.llmclient.record_locator]
        self._create_charge_by_type(resource_locators, ChargeTypes.PROMPT_COMPLETION.value)
        self.append_note(
            f"{self.provider_name} prompt charges: {self.prompt_tokens} prompt tokens, {self.completion_tokens} completion tokens = {self.total_tokens} total tokens charged.",
        )

        self._store_iteration_response()
        serialized_request, serialized_response = self._serialized_iteration()

        chat_response.send(
            sender=self.harness,
            prompt=self.prompt,
            iteration=self.iteration,
            request=serialized_request,
            response=serialized_response,
            messages=self.messages,
        )

    def _store_iteration_response(self) -> None:
        """
        Store the current iteration's response, as JSON, in its iteration's dictionary.

        :raises SmarterIlligalInvocationError: If the iteration's response is not set.
        :raises SmarterValueError: If the second iteration's dictionary is not a dictionary.
        """
        if self.iteration == 1:
            if not self.first_response:
                raise SmarterIlligalInvocationError(
                    f"{self.formatted_class_name}.handle_response(): first_response is required for iteration 1, but was not set."
                )
            self.first_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(self.first_response.model_dump_json())
        if self.iteration >= 2:
            if not self.second_response:
                raise SmarterIlligalInvocationError(
                    f"{self.formatted_class_name}.handle_response(): second_response is required for iteration 2, but was not set."
                )
            if not isinstance(self.second_iteration, dict):
                raise SmarterValueError(
                    f"{self.formatted_class_name}.handle_response(): second_iteration must be a dictionary, got {type(self.second_iteration)}"
                )
            self.second_iteration[_InternalKeys.RESPONSE_KEY] = json.loads(self.second_response.model_dump_json())

    def _serialized_iteration(self) -> tuple[Optional[SmarterDictType], Optional[SmarterDictType]]:
        """
        Return the current iteration's request and response, as the chat_response signal sends them.

        :returns: The request and the response, or (None, None) after the first iteration when there is no
            second iteration.
        """
        if self.iteration == 1:
            serialized_request = self.first_iteration[_InternalKeys.REQUEST_KEY]
            serialized_response = self.first_iteration[_InternalKeys.RESPONSE_KEY]
            return serialized_request, serialized_response
        if self.second_iteration:
            serialized_request = self.second_iteration[_InternalKeys.REQUEST_KEY]
            serialized_response = self.second_iteration[_InternalKeys.RESPONSE_KEY]
            return serialized_request, serialized_response
        return None, None

    def experiment_variant(self, response: SmarterDictType) -> Optional[PromptChatApiExperimentVariant]:
        """
        Return the variant of the LLMClient's A/B test that answered, for the journal.

        :param response: The prompt's final response, as a dict.
        :returns: The variant that answers the session in a split test, or that wrote the second answer of a
            side-by-side pair, with its model and temperature, or None for a prompt that no variant answered.
        """
        side_by_side: Optional[PromptChatApiExperimentVariant] = getattr(self, "side_by_side", None)
        if side_by_side is not None:
            return side_by_side
        settings = getattr(self, "session_settings", None)
        variant = settings.variant if settings is not None else None
        if variant is None:
            return None
        model = response.get(_InternalKeys.MODEL_KEY)
        if not isinstance(model, str):
            model = None
        experiment_variant = PromptChatApiExperimentVariant(
            experiment=variant.experiment,
            variant=variant.variant,
            model=model,
            temperature=self.temperature,
        )
        return experiment_variant

    def handle_completion(self) -> SmarterDictType:
        """
        Handle prompt completion response.

        This method
        formats the final response to be returned to the client.

        :returns: A dictionary representing the final prompt completion response.
        :rtype: dict
        """
        logger.debug("called")
        if not isinstance(self.second_iteration, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: second_iteration must be a dictionary, got {type(self.second_iteration)}"
            )
        response = self.second_iteration.get(_InternalKeys.RESPONSE_KEY) or self.first_iteration.get(
            _InternalKeys.RESPONSE_KEY
        )
        if not isinstance(response, dict):
            raise SmarterValueError(f"{self.formatted_class_name}: response must be a dictionary, got {type(response)}")
        response["metadata"] = {"tool_calls": self.serialized_tool_calls, **self.request_meta_data}

        smarter_message: SmarterDictType = {
            "first_iteration": json.loads(json.dumps(self.first_iteration)),
            "second_iteration": json.loads(json.dumps(self.second_iteration)),
            _InternalKeys.PLUGINS_KEY: [plugin.name for plugin in self.plugins or []],
            _InternalKeys.MESSAGES_KEY: self.new_messages,
        }
        if self.tools:
            smarter_message[_InternalKeys.TOOLS_KEY] = [tool["function"]["name"] for tool in self.tools]
        if self.confirmation is not None:
            # the prompt paused for the user to allow or deny a tool call.
            smarter_message[_InternalKeys.CONFIRMATION_KEY] = self.confirmation.model_dump(mode="json")
        if self.content_choice is not None:
            # the prompt paused for the user to answer a question.
            smarter_message[_InternalKeys.SMARTER_CONTENT_CHOICE_KEY] = self.content_choice.model_dump(mode="json")
        interview_progress = getattr(self, "interview_progress", None)
        if interview_progress is not None:
            # how far the person is through the LLMClient's Interview.
            smarter_message[_InternalKeys.SMARTER_INTERVIEW_KEY] = interview_progress.model_dump(mode="json")
        experiment_variant = self.experiment_variant(response)
        if experiment_variant is not None:
            # which variant of the LLMClient's A/B test answered, so that the journal records which settings wrote
            # each answer.
            smarter_message[_InternalKeys.SMARTER_EXPERIMENT_KEY] = experiment_variant.model_dump(mode="json")
        if self.prompting_user_profile is not None:
            # the workbench's Smarter Chat saves the conversation, as a JSON file, as the request that Smarter
            # sends to the LLM provider.
            provider_request = self.provider_request()
            smarter_message[_InternalKeys.SMARTER_PROVIDER_REQUEST_KEY] = provider_request.model_dump(
                mode="json", exclude_none=True
            )
        response[_InternalKeys.SMARTER_RESPONSE_KEY] = smarter_message
        return response

    def provider_request(self) -> Union[PromptChatApiProviderRequest, PromptChatApiAnthropicRequest]:
        """
        Return the conversation as the request body that Smarter sends to the LLM provider.

        Its messages are the whole conversation, including the latest answer, as
        :func:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages.provider_messages`
        sends them: without Smarter's own messages and fields. Its model, temperature, token limit, reasoning effort and
        tools are the prompt's, and the model's quirks apply, as they do to every request that Smarter sends. See
        :func:`~smarter.lib.openai.model_quirks.apply_model_quirks`. The Provider's api gives the body in its own
        format: see :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi.request_body`.

        :returns: The request body: a :class:`PromptChatApiProviderRequest` for OpenAI's api, or a
            :class:`PromptChatApiAnthropicRequest` for Anthropic's.
        """
        thread = self.messages or []
        body: SmarterDictType = {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.MESSAGES_KEY: provider_messages(thread),
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
        }
        if self.reasoning_effort:
            body[_InternalKeys.REASONING_EFFORT_KEY] = self.reasoning_effort
        if self.tools:
            body[_InternalKeys.TOOLS_KEY] = self.tools
            body[_InternalKeys.TOOL_CHOICE] = OPENAI_TOOL_CHOICE
        apply_model_quirks(body, self.model)
        # the body in the Provider's own api, which is what Smarter sends it (ADR-045, rule 6).
        provider_body = self.provider_api.request_body(body)
        provider_request = PROVIDER_REQUEST_BODY.validate_python(provider_body)
        return provider_request

    def request_meta_data_factory(self):
        """
        Return a dictionary of request meta data.

        This includes
        the model, temperature, max_completion_tokens, and input_text.

        :returns: A dictionary of request meta data.
        :rtype: dict
        """
        logger.debug("called.")
        return {
            _InternalKeys.MODEL_KEY: self.model,
            _InternalKeys.TEMPERATURE_KEY: self.temperature,
            _InternalKeys.REASONING_EFFORT_KEY: self.reasoning_effort,
            _InternalKeys.MAX_COMPLETION_TOKENS_KEY: self.max_completion_tokens,
            "input_text": self.input_text,
        }
