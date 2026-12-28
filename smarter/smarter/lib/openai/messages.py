"""
Functions that create the openai package's chat types, and that extract the text of their content.

Smarter represents messages, content parts and completions with the types of the openai package: ``TypedDict`` classes
for requests and Pydantic models for responses. Type checkers then report changes to the protocol, such as a deprecated
field. See ADR-031.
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

from .enum import OpenAIMessageKeys

MessageContent = Union[
    str,
    Iterable[ChatCompletionContentPartParam],
    Iterable[ChatCompletionContentPartTextParam],
    Iterable[ContentArrayOfContentPart],
    None,
]
"""The content of a message of any role: text, a list of content parts, or None."""


def text_part(text: str) -> ChatCompletionContentPartTextParam:
    """
    Return a text content part.

    :param text: The text.
    :returns: The content part.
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
    Return an assistant message with text, tool calls, or both.

    :param text: The text, or None to omit the content.
    :param tool_calls: The tool calls, if any.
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
    Return the message of a chat completion's choice.

    :param content: The text, or None if the message contains only tool calls or a refusal.
    :param tool_calls: The tool calls, if any.
    :param refusal: The refusal, if any.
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
    Convert the message of a chat completion to an assistant message for a subsequent request.

    The openai package defines separate types for the two, :class:`~openai.types.chat.ChatCompletionMessage` and
    :class:`~openai.types.chat.ChatCompletionAssistantMessageParam`, and no conversion between them.

    :param message: The message of the completion.
    :returns: The assistant message.
    """
    fields = message.model_dump(mode="json")
    assistant = cast(ChatCompletionAssistantMessageParam, fields)
    return assistant


def user_message(content: Union[str, list[ChatCompletionContentPartParam]]) -> ChatCompletionUserMessageParam:
    """
    Return a user message.

    :param content: The text, or a list of content parts: text, images, audio or files.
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
    Return a user message with one text part for each text.

    :param texts: The texts.
    :returns: The message.
    """
    parts: list[ChatCompletionContentPartParam] = [text_part(text) for text in texts]
    message = user_message(parts)
    return message


def tool_message(content: str, tool_call_id: str = "") -> ChatCompletionToolMessageParam:
    """
    Return a tool message, which contains the result of a tool call.

    :param content: The result.
    :param tool_call_id: The id of the tool call.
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
"""The type adapter with which :func:`messages_json` validates messages."""


def messages_json(messages: Iterable[Mapping[str, object]]) -> list[JsonValue]:
    """
    Validate messages as JSON values, e.g. for storage in a journal entry.

    :param messages: The messages.
    :returns: The messages, typed as JSON values.
    :raises pydantic.ValidationError: If a message contains a value that JSON can't represent.
    """
    values = list(messages)
    json_values = MESSAGES_JSON.validate_python(values)
    return json_values


def reply(texts: list[str], completion_id: str = "", model: str = "") -> ChatCompletion:
    """
    Return a chat completion with the given texts, without calling a model.

    :param texts: The text of each choice.
    :param completion_id: The id of the completion.
    :param model: The model to which the completion is attributed.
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

    :param content: The content.
    :returns: The text, or the text of each text part, in order. Other content parts are omitted.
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
    Return the text of a message's content as one string.

    :param content: The content.
    :returns: The concatenated text parts.
    """
    texts = content_texts(content)
    text = "".join(texts)
    return text


def reply_texts(completion: ChatCompletion) -> list[str]:
    """
    Return the text of each choice of a chat completion.

    :param completion: The chat completion.
    :returns: The texts. A choice without text yields an empty string.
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
