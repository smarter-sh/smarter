"""
Build each request that a prompt sends to the LLM.

A prompt sends its first request with the conversation and the tools that the LLM may call
(:meth:`RequestsMixin.prep_first_request`), and, after each round of tool calls, a second one with their
results (:meth:`RequestsMixin.prep_second_request`). Before each, a long conversation is compacted
(:meth:`RequestsMixin.compact_context_if_needed`, see
:mod:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`). Each request's messages
are the thread without Smarter's own messages (:func:`~.messages.provider_messages`), and its system prompt gets what
Smarter knows about the visitor: their profile and the facts that the LLMClient remembers about them. In sandbox mode,
each tool that a request offers is also shown to the prompt engineer as a note.
"""

from typing import Callable, Optional

from openai.types.chat import ChatCompletionMessageParam

from smarter.apps.backoffice.prompt.signals import (
    chat_request,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction.records import (
    CompactionTrigger,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    MAX_HISTORY_CHARACTERS,
    OPENAI_TOOL_CHOICE,
    should_log,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages import (
    add_markdown_system_prompt,
    add_to_system_prompt,
    provider_messages,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.toolkits import (
    ToolkitsMixin,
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
from smarter.common.exceptions import (
    SmarterValueError,
)
from smarter.lib import json, logging
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import SmarterDictType

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class RequestsMixin(ToolkitsMixin):
    """
    Prepare each request of a prompt.

    The request's messages are the conversation's history without Smarter's own messages and
    fields. See :attr:`openai_messages` and :func:`~.messages.provider_messages`.
    """

    harness: Callable[..., SmarterChatCompletionResponseType]
    """
    The prompt's entry point, which this mixin's signals name as their sender.

    The class that uses this mixin defines it, as
    :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness.harness`.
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
        return provider_messages(messages, max_characters=self.history_character_limit())

    def history_character_limit(self) -> int:
        """
        Return the most characters of the conversation that a request sends; its oldest turns are cut past them.

        :class:`~.compaction.mixin.CompactionMixin` gives the prompt's own limit, from its model's window and its
        LLMClient's budget.

        :returns: :data:`~.const.MAX_HISTORY_CHARACTERS`.
        """
        return MAX_HISTORY_CHARACTERS

    def compact_context_if_needed(self, trigger: CompactionTrigger = "threshold") -> bool:
        """
        Compact a long conversation before a request, which :class:`~.compaction.mixin.CompactionMixin` does.

        :param trigger: Why: before a request, or after the model rejected one as too long.
        :returns: False: nothing is compacted here.
        """
        return False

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
        # after the history is marked, so that the chat shows the compaction's note as this prompt's.
        self.compact_context_if_needed()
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
        # the tools' results may be long, e.g. a web page or a query's rows.
        self.compact_context_if_needed()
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


__all__ = ["RequestsMixin"]
