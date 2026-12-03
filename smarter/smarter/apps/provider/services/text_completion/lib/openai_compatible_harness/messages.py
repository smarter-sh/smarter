"""The messages of a conversation, as they are sent to the LLM provider."""

from smarter.apps.provider.services.text_completion.const import OpenAIMessageKeys
from smarter.apps.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.provider.services.text_completion.lib.openai_compatible_harness.const import (
    MARKDOWN_SYSTEM_PROMPT,
    MAX_HISTORY_CHARACTERS,
)
from smarter.apps.provider.services.text_completion.utils import (
    cap_message_history,
    pair_tool_messages,
)
from smarter.lib.typing import SmarterDictType


def add_markdown_system_prompt(messages: list[SmarterDictType]) -> list[SmarterDictType]:
    """
    Tell the LLM that its responses may use Markdown.

    :data:`MARKDOWN_SYSTEM_PROMPT` is appended to the first system message, or is the system
    message of a thread that has none. The messages are copies, so the conversation's history
    is unchanged.

    :param messages: The request's messages.
    :type messages: list[SmarterDictType]

    :returns: The request's messages, with the Markdown instructions.
    :rtype: list[SmarterDictType]
    """
    for i, message in enumerate(messages):
        if message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY) == OpenAIMessageKeys.SYSTEM_MESSAGE_KEY:
            content = message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY) or ""
            if MARKDOWN_SYSTEM_PROMPT not in content:
                messages[i] = {
                    **message,
                    OpenAIMessageKeys.MESSAGE_CONTENT_KEY: f"{content}\n\n{MARKDOWN_SYSTEM_PROMPT}".strip(),
                }
            return messages
    return [
        {
            OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
            OpenAIMessageKeys.MESSAGE_CONTENT_KEY: MARKDOWN_SYSTEM_PROMPT,
        },
        *messages,
    ]


def provider_messages(messages: list[SmarterDictType]) -> list[SmarterDictType]:
    """
    Return a conversation's messages as they are sent to the LLM provider.

    The conversation's history holds Smarter's own messages and fields, which are only displayed
    in the chat, and which an OpenAI-compatible api would reject. This is the one place that
    removes them, for every request that Smarter sends, and for the request that the workbench
    downloads (see :class:`~smarter.apps.prompt.views.detailviews.prompt_provider_request_view.PromptProviderRequestView`):

    - only the messages whose role is in :attr:`OpenAIMessageKeys.all` are kept, so the ``smarter``
      and ``smarter_error`` messages are left out.
    - the ``smarter_is_new`` field is removed.
    - :data:`MARKDOWN_SYSTEM_PROMPT` is added to the system prompt.
    - the oldest turns are left out of a long conversation (:data:`MAX_HISTORY_CHARACTERS`).
    - every tool call is paired with its reply.

    The messages are copies, so the conversation's history is unchanged.

    :param messages: The conversation's messages, as they are saved in its history.
    :type messages: list[SmarterDictType]
    :returns: The request's messages.
    :rtype: list[SmarterDictType]
    """
    retval = []
    for message in messages:
        role = message.get(OpenAIMessageKeys.MESSAGE_ROLE_KEY)
        if role not in OpenAIMessageKeys.all:
            continue
        message_copy = message.copy()
        message_copy.pop(_InternalKeys.SMARTER_IS_NEW, None)
        retval.append(message_copy)
    retval = add_markdown_system_prompt(retval)
    retval = cap_message_history(retval, MAX_HISTORY_CHARACTERS)
    # the thread may come from the client, which keeps the tool replies but not the
    # assistant's tool_calls, and OpenAI refuses a tool reply without its tool call.
    retval = pair_tool_messages(retval)
    return retval
