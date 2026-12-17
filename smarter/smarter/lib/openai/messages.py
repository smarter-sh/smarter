"""
Build the openai package's chat types from plain text, and read their text back.

Smarter never writes the OpenAI protocol's JSON by hand: a message, a content part or a chat
completion is built with the openai package's own types (the ``...Param`` TypedDicts for what is
sent, the Pydantic models for what comes back), so that a change to the protocol, or a deprecated
field, shows up in the type checkers rather than as code that quietly stops working. These
helpers build the common ones from text. See ADR-031.
"""

from collections.abc import Iterable, Mapping
from typing import Optional, Union, cast

from openai.types.chat import (
    ChatCompletion,
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionMessage,
    ChatCompletionMessageToolCallParam,
    ChatCompletionMessageToolCallUnion,
    ChatCompletionSystemMessageParam,
    ChatCompletionToolMessageParam,
    ChatCompletionUserMessageParam,
)
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_assistant_message_param import (
    ContentArrayOfContentPart,
)
from pydantic import JsonValue, TypeAdapter

from smarter.lib.openai.enum import OpenAIMessageKeys

MessageContent = Union[
    str,
    Iterable[ChatCompletionContentPartParam],
    Iterable[ChatCompletionContentPartTextParam],
    Iterable[ContentArrayOfContentPart],
    None,
]
"""A message's content, as the openai types of every role allow it: text, a list of parts, or nothing."""


def text_part(text: str) -> ChatCompletionContentPartTextParam:
    """
    Return a text part of a message's content.

    :param text: The text.
    :returns: The part.
    """
    part = ChatCompletionContentPartTextParam(type="text", text=text)
    return part


def system_message(text: str) -> ChatCompletionSystemMessageParam:
    """
    Return a system message.

    :param text: The system prompt.
    :returns: The message.
    """
    fields = {
        OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.SYSTEM_MESSAGE_KEY,
        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: text,
    }
    # the role is read from the openai package at runtime, so type checkers can't see that it is the system role.
    message = cast(ChatCompletionSystemMessageParam, fields)
    return message


def assistant_message(
    text: Optional[str] = None,
    tool_calls: Optional[list[ChatCompletionMessageToolCallParam]] = None,
) -> ChatCompletionAssistantMessageParam:
    """
    Return an assistant message: a text, tool calls, or both.

    :param text: The assistant's text, or None for a message of tool calls alone, which has no content.
    :param tool_calls: The tool calls that it asks for, if any.
    :returns: The message.
    """
    fields: dict[str, object] = {OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY}
    if text is not None:
        fields[OpenAIMessageKeys.MESSAGE_CONTENT_KEY] = text
    if tool_calls is not None:
        fields[OpenAIMessageKeys.TOOL_CALLS_KEY] = tool_calls
    # the role is read from the openai package at runtime, so type checkers can't see that it is the assistant role.
    message = cast(ChatCompletionAssistantMessageParam, fields)
    return message


def reply_message(
    content: Optional[str] = None,
    tool_calls: Optional[list[ChatCompletionMessageToolCallUnion]] = None,
    refusal: Optional[str] = None,
) -> ChatCompletionMessage:
    """
    Return an LLM's reply message, as a chat completion's choice holds it.

    :param content: The reply's text, or None for a reply of tool calls or a refusal.
    :param tool_calls: The tool calls that it asks for, if any.
    :param refusal: The model's refusal, if it refused.
    :returns: The message.
    """
    # validated rather than constructed: the role is read from the openai package at runtime.
    fields = {
        OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY,
        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: content,
        OpenAIMessageKeys.TOOL_CALLS_KEY: tool_calls,
        OpenAIMessageKeys.REFUSAL_KEY: refusal,
    }
    message = ChatCompletionMessage.model_validate(fields)
    return message


def assistant_message_of(message: ChatCompletionMessage) -> ChatCompletionAssistantMessageParam:
    """
    Return the assistant message of a chat completion's reply, as it is sent back to the model with the conversation.

    The openai package types a reply (:class:`~openai.types.chat.ChatCompletionMessage`, a model) and the
    message that repeats it in a later request (:class:`~openai.types.chat.ChatCompletionAssistantMessageParam`,
    a TypedDict) separately, without a conversion, and the reply's JSON is the message's shape.

    :param message: The reply.
    :returns: The assistant message.
    """
    fields = message.model_dump(mode="json")
    assistant = cast(ChatCompletionAssistantMessageParam, fields)
    return assistant


def user_message(content: Union[str, list[ChatCompletionContentPartParam]]) -> ChatCompletionUserMessageParam:
    """
    Return a user message.

    :param content: The user's text, or the parts of its content: texts, images, audio or files.
    :returns: The message.
    """
    fields = {
        OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.USER_MESSAGE_KEY,
        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: content,
    }
    # the role is read from the openai package at runtime, so type checkers can't see that it is the user role.
    message = cast(ChatCompletionUserMessageParam, fields)
    return message


def user_message_of_parts(texts: list[str]) -> ChatCompletionUserMessageParam:
    """
    Return a user message with one text part per text.

    :param texts: The texts.
    :returns: The message.
    """
    parts: list[ChatCompletionContentPartParam] = [text_part(text) for text in texts]
    message = user_message(parts)
    return message


def tool_message(content: str, tool_call_id: str = "") -> ChatCompletionToolMessageParam:
    """
    Return a tool message: a tool's result, as the LLM reads it.

    :param content: The tool's result.
    :param tool_call_id: The id of the tool call that it answers, if there is one.
    :returns: The message.
    """
    fields = {
        OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.TOOL_MESSAGE_KEY,
        OpenAIMessageKeys.TOOL_CALL_ID: tool_call_id,
        OpenAIMessageKeys.MESSAGE_CONTENT_KEY: content,
    }
    # the role is read from the openai package at runtime, so type checkers can't see that it is the tool role.
    message = cast(ChatCompletionToolMessageParam, fields)
    return message


MESSAGES_JSON = TypeAdapter(list[JsonValue])
"""Validates a list of messages as JSON, for :func:`messages_json`."""


def messages_json(messages: Iterable[Mapping[str, object]]) -> list[JsonValue]:
    """
    Return messages as plain JSON, for a record that stores them as JSON, such as the journal.

    The openai types are TypedDicts, which are already JSON at runtime; this checks it, and gives
    them the type that a JSON record's fields have.

    :param messages: The messages, as the builders here return them.
    :returns: The same messages, as JSON.
    :raises pydantic.ValidationError: When a message holds something that isn't JSON.
    """
    values = list(messages)
    json_values = MESSAGES_JSON.validate_python(values)
    return json_values


def reply(texts: list[str], completion_id: str = "", model: str = "") -> ChatCompletion:
    """
    Return a chat completion with one choice per text, each the assistant's reply, that no model returned.

    :param texts: The replies.
    :param completion_id: The completion's id.
    :param model: The model that it is attributed to, if any.
    :returns: The chat completion.
    """
    choices = []
    for index, text in enumerate(texts):
        message = reply_message(text)
        choice = Choice(index=index, finish_reason="stop", message=message)
        choices.append(choice)
    completion = ChatCompletion(
        id=completion_id,
        object="chat.completion",
        created=0,
        model=model,
        choices=choices,
    )
    return completion


def content_texts(content: MessageContent) -> list[str]:
    """
    Return the texts of a message's content.

    :param content: The content: a text, or a list of parts, of which the text parts are read.
    :returns: The text, or the text of each text part, in order. Empty for no content.
    """
    if content is None:
        return []
    if isinstance(content, str):
        return [content]
    texts = []
    for part in content:
        if part["type"] == "text":
            texts.append(part["text"])
    return texts


def content_text(content: MessageContent) -> str:
    """
    Return the text of a message's content, its text parts joined.

    :param content: The content.
    :returns: The text.
    """
    texts = content_texts(content)
    text = "".join(texts)
    return text


def reply_texts(completion: ChatCompletion) -> list[str]:
    """
    Return the text of each choice of a chat completion.

    :param completion: The chat completion.
    :returns: Each choice's message content, or an empty string for a choice without one.
    """
    texts = []
    for choice in completion.choices:
        content = choice.message.content or ""
        texts.append(content)
    return texts


__all__ = [
    "MessageContent",
    "assistant_message",
    "assistant_message_of",
    "content_text",
    "content_texts",
    "reply",
    "reply_texts",
    "system_message",
    "text_part",
    "tool_message",
    "user_message",
    "user_message_of_parts",
]
